"""C5 33.31.69 output DSP selector check and paired offline ARM64 callback replay.

This is an exact-image audio analysis, not a full DSP emulator. It decodes
only the constant comparisons and message fields used by this particular
output procedure. No device access, audio playback or format overrides.
"""
import json
from hashlib import sha256

from firmware import HERE, check

DSP_SHA = "c4f8827fb3e5c2a6545e897922fc46dcb7eb65d0fb4117404bdcdc5a0eae1ca6"
INPUT = HERE / "inputs/dsp1-observation.bin"
SAVED = HERE / "dsp-status-results.json"
BUILD = HERE / "build"
IMAGE_BIAS = 0x5FFFFA3C
FIRST = 0x12F746
JOIN = 0x12F75C
SEND = 0x12FA67


def trace_dsp(data):
    check(len(data)==3256768 and sha256(data).hexdigest()==DSP_SHA, "DSP1 mismatch")

    def u(p,n=3):
        return int.from_bytes(data[p:p+n],"little")

    def expect(p,h):
        expected=bytes.fromhex(h)
        check(data[p:p+len(expected)]==expected,"unexpected DSP instruction at "+hex(p))

    def literal(p,reg):
        # Little-endian Xtensa L32R, using the aligned literal pool.
        check(data[p]==(reg<<4 | 1),"literal register")
        k=((p+3)&~3)+4*(u(p+1,2)-65536)
        check(0<k<p,"literal not in pool")
        q=u(k,4)-IMAGE_BIAS
        check(0<q<len(data)-32,"literal outside image")
        return q

    def string(p,reg=11):
        start=literal(p,reg)
        end=data.index(b"\0",start,start+32)
        return data[start:end].decode("ascii")

    def jump(p):
        op=u(p)
        check(op&63==6,"expected jump")
        displacement=op>>6
        return p+4+displacement-(1<<18 if displacement & (1<<17) else 0)

    def branch(p):
        op=u(p)
        if data[p]==0x56:
            check((op>>8)&15==10,"expected compare result")
            return p+3,p+4+(op>>12)  # forward BNEZ a10
        check(data[p]&0xCF==0xCC and data[p+1]&15==10,"expected short BNEZ")
        return p+2,p+4+(data[p]&48)+(data[p+1]>>4)

    def immediate(p,reg):
        if data[p]==0x0c:
            check(data[p+1]&15==reg,"short immediate")
            return p+2,data[p+1]>>4
        check(data[p]==(reg<<4 | 2) and data[p+1]==0xa0,"immediate")
        return p+3,data[p+2]

    # The selector initializes word zero and obtains three more fields.
    expect(0x12F6C4,"0c 0b")
    expect(0x12F6CE,"b9 81")
    check(string(0x12F6D2)=="codec" and string(0x12F6B8,12)=="pcm","codec property")
    expect(0x12F6DF,"a2 61 2c")
    for key,load,save,store in (("channels",0x12F6DC,0x12F6EC,"a9 91"),
                                 ("data-rate",0x12F6E9,0x12F6F9,"a9 a1"),
                                 ("acmod",0x12F6F6,0x12F705,"a9 b1")):
        check(string(load)==key,key)
        expect(save,store)
    check(string(0x12F702)=="es","elementary stream flag")

    # Decode each case, following the mismatch branch to the next case.
    p=FIRST
    cases=[]
    for index in range(11):
        expect(p,"a2 21 2c")
        name=string(p+3)
        pos,n=immediate(p+6,12)
        check(len(name)==n,"compare length")
        compare=literal(pos,8)
        check(compare==0x2AD2E4,"comparison target")
        expect(compare,"36 41 00 3d f0 76 94 10 82 03 00 72 02 00 87 97 0b")
        expect(pos+3,"e0 08 00")
        pos+=6
        if index==10:
            # Terminal prefix test. Keep the original word on a mismatch.
            expect(pos,"f8 81")
            pos,value=immediate(pos+2,8)
            expect(pos,"a0 f8 83 f9 81")   # MOVEQZ followed by store to SP+32
            check(jump(pos+5)==JOIN,"core join")
        else:
            preloaded=data[pos]==0x0c
            if preloaded:
                reg=data[pos+1]&15
                pos,value=immediate(pos,reg)
            pos,p=branch(pos)
            if not preloaded:
                reg=data[pos+1]&15
                pos,value=immediate(pos,reg)
            check(data[pos]==(reg<<4 | 9) and data[pos+1]==0x81,"store to SP+32")
            check((pos+2 if index==0 else jump(pos+2))==JOIN,"common selector continuation")
        cases.append((name,value))

    check([name for name,_ in cases]==["pcm","ac3","eac3","aac","mat","dts_hd_ma",
          "dtsx_p1","dtsx_p2","dts_ma","dts_hd","dts"],"unexpected selector order")
    check([v for _,v in cases[:5]]==list(range(5)),"control mapping")
    # Word zero also participates in the format-change comparison.
    expect(0x12F860,"d8 81 d2 65 13 b2 65 15 77 9d 69")
    check(0x12F868+4+data[0x12F86A]==0x12F8D5,"change branch")
    expect(0x12F8E1,"0c 17")
    check(jump(0x12F8E3)==0x12F888,"changed output")
    # Output type discrimination. Both ARC and SPDIF have a path to this send.
    check(string(0x12F897)=="output_spdif" and string(0x12F8A9)=="output_arc","outputs")
    for p in (0x12F8A4,0x12F8B6):
        check(data[p]==0x16 and (data[p+1]&15)==10 and p+4+(u(p)>>12)==SEND,
              "output matched branch")
    check(string(SEND+6,12)=="output_status","message name")
    expect(SEND+9,"d2 c1 20 e2 a0 10 65 8f dd")  # SP+32, 16 bytes, call
    expect(0x10D36C,"36 41 00 20 a2 20 30 b3 20 40 c4 20 dd 05 ed 06")
    check(((SEND+15+4)&~3)+4*((u(SEND+15)>>6)-(1<<18))==0x10D36C,"status call")

    def select(label):
        return next((code for prefix,code in cases if label.startswith(prefix)),0)

    check(select("other")==0 and select("dts")==5,"terminal selection")
    return dict(dsp_sha256=DSP_SHA, comparison_order=[name for name,_ in cases],
                first_word=dict(cases), payload=["format","channels","data-rate","acmod"],
                bytes=16, message="output_status", destination="output_arc",
                meaning="Conditional on matching metadata and taking the notification path",
                actual_event_observed=False)


def driver_replay(trace,elf):
    import validate as base
    from output import OutputC5,OutputPolicy,payload,Finding,Disposition
    from firmware import load
    from lg_audio import INPUT, SINK, LINK, STATUS, CALLBACK
    from policy import FLAGS
    from recovery import Guard, Identity
    from target import verify

    image,module=load()
    ref=verify(image,module)
    names=ref["status_labels"]
    check(names==["pcm","ac3","eac3","aac","mat","???"],"unexpected label table")
    check([trace["first_word"][n] for n in names[:5]]==list(range(5)),"controls disagree")
    core=trace["first_word"]["dts"]
    check(core==5 and names[core]=="???","unexpected DTS hypothesis")
    lab=OutputC5(image)

    def reference_control(kind):
        # Isolated stock reference CPU only. Never dispatch an unbounded code
        # or feed the original callback in the guarded test.
        check(0<=kind<len(names) and not lab.guarded and lab.policy is None,"reference only")
        lab.calls.clear()
        lab.u.mem_write(STATUS,payload(kind))
        check(lab.run(CALLBACK,STATUS,16,SINK)==0,"reference callback")
        rejected=[]
        labels=[]
        for args in lab.arguments("log"):
            template=image[args[5]:args[5]+100].split(b"\0")[0]
            if b"default pcm output" in template:
                rejected.append(args[6])
            if template.startswith(b"%s %s %d ch"):
                pointer=args[7]-LINK
                check(0<pointer<len(image)-16,"invalid reference label")
                labels.append(image[pointer:pointer+16].split(b"\0")[0].decode("ascii"))
        check(labels==[names[kind]],"unexpected label")
        return dict(event=kind,label=labels[0],selected=lab.r(SINK+0x44),
                    rejected=rejected,format_requests=[a[0] for a in lab.arguments("earc_format")],
                    mute_requests=[a[0] for a in lab.arguments("earc_mute")])

    table={}
    for previous in (None,0,1,2,3,4):
        lab.reset()
        if previous is not None:
            before=reference_control(previous)
            check(before["selected"]==previous and not before["rejected"],"control selection")
        after=reference_control(core)
        check(after["selected"]==0 and after["rejected"]==[core],"missing PCM fallback")
        check(after["format_requests"]==([] if previous==0 else [0]),"format transition")
        check(after["mute_requests"]==([] if previous==0 else [1,0]),"mute transition")
        table["initial" if previous is None else names[previous]]=after

    checks=[]
    for index in (0,1):
        m=OutputC5(image)
        m.reset(index=index,connected=False)
        # The observed sink is a recorded fixture, never a live target.
        o=Identity(47,index,m.r(INPUT+0x44),m.decoder_reply,0x03240001)
        p=OutputPolicy(elf)
        g=Guard(m,p,base.CORE,owner=o,fallback=base.FALLBACK)
        g.arm(100)
        g.progress(200,4096,8192,4)
        decision=g.output(payload(core),output=3,epoch=o.epoch,adec=index,uid=o.hdmi,
                          decoder_uid=o.decoder,sink=o.sink,flags=FLAGS,sequence=1,
                          observed_ms=220,now=230)
        check(decision["disposition"]==Disposition.ABORT_AND_RESTORE and
              decision["finding"]==Finding.DTS_CORE_CANDIDATE and decision["format"]==core,
              "guard must retain the numeric report and stop")
        check(g.state=="quiesced" and m.callback_count==0 and not m.edges and
              g.model.values==g.snapshot and m.mute_words()==(1,1,1) and
              all(a[0]==1 for a in m.arguments("earc_mute")), "guard recovery")
        checks.append(dict(adec=index, retained=core, classification="DTS core candidate",
                           unmute_requests=0,stock_callbacks=0,final=g.state))
    return dict(model=ref["model"],firmware=ref["firmware"],kernel=ref["kernel_sha256"],
                stock_emulated=table,guard_simulated=checks)


if __name__=="__main__":
    import validate as base
    source="fresh local DSP1 image" if INPUT.is_file() else "saved DSP selector findings"
    if INPUT.is_file():
        dsp=trace_dsp(INPUT.read_bytes())
    else:
        dsp=json.loads(SAVED.read_text(encoding="utf-8"))["selector"]
        check(dsp["dsp_sha256"]==DSP_SHA,"wrong reference image")
    elf=base.compile_policy(output_status=True)
    result=dict(source=source,selector=dsp,receiver_tested=False,live_dts_event=False,
                callback=driver_replay(dsp,elf),script_sha256_lf=sha256(
                    (HERE/"dsp_status.py").read_bytes().replace(b"\r\n",b"\n")).hexdigest())
    report=BUILD/"dsp-status.json"
    report.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    print("PASS using",source)
    print("DTS core selection",dsp["first_word"]["dts"],"stock PCM fallback and guarded stop verified offline")
