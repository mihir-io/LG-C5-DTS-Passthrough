"""Local, read-only decision on whether the C5 guard has a real audio binding.
Only uses the captured audio controls, the target image and the compiled guard.
No activation, driver installation, private address resolution on a live TV,
or alteration of the source format list.
"""
from hashlib import sha256
from io import BytesIO
from struct import unpack_from
import re,json
from capstone import Cs,CS_ARCH_ARM64,CS_MODE_LITTLE_ENDIAN
from elftools.elf.elffile import ELFFile
from firmware import HERE,load,check
from target import verify,captured
from c5_link import BIND
from pcm_observe import identity,observed,PCM,BUILD
from lg_audio import GATE

NAMES=("mute_read","mute_write","route_read","route_write","stop_read","stop_write",
       "query","property","hardware_mute")
SRC=("dts_guard.c","check_dts_guard.py","dts_readiness.py","dts_audio_scan.py",
     "core.c","output.c","hardware.c","driver_link.c","loss_link.c","blocked_link.c",
     "core.h","output.h","device.h","hardware.h","timeout_guard.h","peer_guard.c",
     "pcm_observe.py","pcm_interrupt.py","lg_audio.py","driver_transport.py","audio_port.py",
     "c5_link.py","device_lab.py","recovery.py","transport.py","policy.py","loss_lab.py")
def hashes():
    return {f:sha256((HERE/f).read_bytes().replace(b"\r\n",b"\n")).hexdigest() for f in SRC}

def export_table(image):
    # PREL32 layout pinned exclusively to the already verified C5 image.
    start,end=0x1892c58,0x18b2f8c
    def label(i):
        check(end<=i<0x18ec000 and image[i-1]==0,"string pool")
        s=image[i:i+192].partition(b"\0")[0]
        check(re.fullmatch(rb"[A-Za-z_][A-Za-z_0-9]*",s),"export name")
        return s.decode("ascii")
    table={}
    for pos in range(start,end,12):
        val,name,space=unpack_from("<iii",image,pos)
        symbol=label(pos+4+name)
        if space:label(pos+8+space)
        check(symbol not in table,"ambiguous export")
        table[symbol]=pos+val
    check(len(table)==10991 and list(table)[0]=="ADEC_GetErrorString" and
          list(table)[-1]=="zs_unmap_object","export layout")
    return table

def assess():
    img,ref=load()
    pin=verify(img,ref)
    scan=json.loads((HERE/"build/dts-audio-api.json").read_text())
    a,b=scan["pcm"],scan["end"]
    check(pin["build_id"]==scan["build"]==BUILD and identity(a)==identity(b) and
          observed(a)==observed(b)==(0,0,0) and a["underflow"]==b["underflow"],"live link")
    for key,slot in (("input","source"),("decoder","decoder"),("gain","gain"),
                     ("controller","controller"),("earc","output")):
        uid=a[slot].rsplit("_",1)[1]
        check("uid=0x"+uid in scan[key]["status"],"different instance "+slot)
    # 80 is unrelated to output hold. Parse exactly the six queried controls.
    titles=dict(scan["controls"])
    from audio_readback import NAMES as specs
    vals={}
    for n in (20,21,22,81,91,92):
        head,layout,data=scan["alsa"][str(n)]
        title,k=specs[n]
        check(head=="numid=%d,iface=MIXER,name='%s'"%(n,title) and titles[str(n)]==title and
              layout.startswith("; type=INTEGER,access=rw------,values=%d,"%k) and
              re.fullmatch(r": values=\d+(,\d+)*",data),"ALSA control "+str(n))
        v=list(map(int,data.split("=")[1].split(",")))
        check(len(v)==k,"wrong ALSA record length")
        vals[str(n)]=v
    check(vals["81"]==a["mixer"] and vals["91"]==[1] and vals["92"]==PCM and
          vals["21"][2:]==[1,1] and vals["22"][2:]==[1,0],"PCM controls")
    decoder,=[x for x in scan["decoder"]["properties"] if x.startswith("decoder-uid=")]
    check(decoder=="decoder-uid=<unknown_type>","decoder evidence changed, review")
    table=export_table(img)
    md=Cs(CS_ARCH_ARM64,CS_MODE_LITTLE_ENDIAN)
    def code(pos,n):
        return [(x.mnemonic,x.op_str) for x in md.disasm(img[pos:pos+n],pos)]
    gate=code(GATE,8)
    check(gate==[("mov","w0, #0"),("ret","")],"stock support decision changed")
    sync=code(table["aimc_send_command_sync"],28)
    query=code(BIND[6],220)
    check(("mov","x6, #0") in sync and ("mov","x6, x23") in query and
          ("mov","x23, x2") in query and ("bl","#0xc06450") in query and
          ("bl","#0xc06450") in sync,"query response path")
    direct={n:[symbol for symbol,val in table.items() if val==addr] for n,addr in zip(NAMES,BIND)}
    candidates=("aimc_send_command_sync","aimc_send_command","aimc_register_named_event",
        "aimc_unregister_named_event","snd_ctl_find_numid","bm_get_block_info_by_index")
    check(set(candidates)<=set(table) and not any(direct.values()),"audio exports changed")
    log=json.loads(captured("C5-Stage-2-evidence.json"))
    rejected=sum("codec 48 (DTS) is not suppported" in s for s in log["dtsOn"]["kernelAudio"])
    check(rejected==2,"prior live rejection evidence")
    obj=(HERE/"build/dts-guard.elf").read_bytes()
    f=ELFFile(BytesIO(obj))
    syms=f.get_section_by_name(".symtab")
    slot,=syms.get_symbol_by_name("lab_audio")
    section=f.get_section(slot["st_shndx"])
    begin=slot["st_value"]-section["sh_addr"]
    check(slot["st_size"]==72 and section.data()[begin:begin+72]==bytes(72),"unsupported table change")
    replay=json.loads((HERE/"build/joint-guard.json").read_text())
    check(sha256(obj).hexdigest()==replay["build"]["sha256"],"wrong guard binary")
    return dict(live=dict(read_utc=scan["collected_utc"],build=BUILD,first=a,second=b,
                          mixer=vals,control_count=len(scan["controls"]),decoder_property=decoder,
                          decoder_status=scan["decoder"]["status"],
                          gain_mutes=[x for x in scan["gain"]["properties"] if x.startswith("mute-")],
                          controller_mute=[x for x in scan["controller"]["properties"] if x.startswith("mute-")],
                          earc_property_names=[x.partition("=")[0] for x in scan["earc"]["properties"]]),
                target=dict(image_sha256=pin["kernel_sha256"],stock_dts_gate=gate,
                         prior_live_rejections=rejected,export_count=len(table),direct_exports=direct,
                         alternate_exports=candidates,public_sync_reply_argument="zero",
                         property_getter_reply_argument="caller's result address"),
                result="No live binding. No source permit. No playback.",
                guard_table_bound_entries=0,replay=replay,sha256_lf=hashes())

if __name__=="__main__":
    evidence=assess()
    print(evidence["result"],"Stock gate",evidence["target"]["stock_dts_gate"])
    (HERE/"build/dts-readiness.json").write_text(json.dumps(evidence,indent=2)+"\n",encoding="ascii")
