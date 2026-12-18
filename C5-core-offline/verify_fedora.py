"""Recheck local evidence for the C5 HDMI 3 trials. No device connections."""
import json, re, sys
from hashlib import sha256
from verify_resident_port import verify_stock, read, CUE, HERE
from fedora_probe import get, profile, BASE, LINK, STOCK, TRIAL, check
from fedora_source import FILES

SINK="alsa_output.pci-0000_00_03.0.hdmi-surround"
EMPTY=sha256(b"").hexdigest()
CASES=(("core1","ma1","ma-auto1","ma-opt1","core-auto2","ma-auto2","ma-opt2","core-opt2"),
       ("core-opt3",),("core-quiet1","core-gap1"))
STOPS={"core-opt2":"driver instance changed","core-opt3":"controller stopped",
       "core-quiet1":"no quiet HDMI interval"}
def nhk(x):
    app,(a,b),edid=x
    check(app==BASE and b>a>0 and edid==LINK,"NHK return")

def source(x,codec,dropped):
    kind,(fmt,_,spec,aes,edid,pin)=x["events"][0]
    hd=codec=="DTS_HD"
    hz="192000" if hd else "48000"
    check(kind=="ready" and fmt==codec and edid==TRIAL and
          aes==[4 if codec=="PCM" else 6,130,0,14 if hd else 2] and
          "channels: "+("8" if hd else "2") in spec and "format: S16_LE" in spec
          and any(s.startswith("rate: "+hz+" ") for s in spec),"ALSA")
    check(pin==(sha256(bytes(196608)).hexdigest() if codec=="PCM" else FILES[codec][2]),"carrier")
    rows=[s for k,s in x["events"] if k=="sample"]
    check(len(rows)>=2 and all(s[1] and s[2]==TRIAL for s in rows[:-1]) and
          rows[-1][2]==(EMPTY if dropped else TRIAL),"Fedora link")
    k,d=x["events"][-1]
    check(k=="done" and not x["exit"] and not x["stderr"] and not d[0] and d[1]>0 and
          d[2:]==[[4,130,0,2],"closed",SINK,""],"Fedora restore")

def audio(t,begin,end,core):
    hz,channels=("48000","2") if core else ("192000","8")
    code="DTS" if core else "DTS_HD"
    def clock(line):
        a,b=re.match(r"\[\s*(\d+)\.(\d{6})\]",line).groups()
        return int(a)*1000000+int(b)
    log=[(clock(line),line) for line in t["out"] if begin<=clock(line)<end]
    match=[ts for ts,line in log if "eARC Output Format : 1, "+hz in line and
           any(0<=tc-ts<10000 and "ARC ??? "+channels+" ch" in event and hz+" Hz" in event
               for tc,event in log)]
    check(match and not any(ts>match[0] and "eARC Output Format : 0," in line for ts,line in log),
          "encoded output missing or interrupted")
    count=[x[2] for x in t["signal"] if x[0]<=begin][-1]
    sig=[s for s in t["signal"] if begin+3200000<s[0]<end]
    tail=[x for x in t["rows"] if begin+3200000<x[0]<end]
    check(len(sig)>=2 and all(s[2]==count+1 and s[3:7]==[TRIAL,"eARC","1","1"] and
          min(int(s[7]),int(s[8]))>0 and s[9:]==[code,hz] for s in sig),"live HDMI audio")
    check(len(tail)>6 and all(x[1:5]==[code,hz,"HDMI_PORT1","1"] and x[7:10]==["0","On","0"]
          for x in tail) and len({x[-1] for x in tail})==1,"late audio or underflow")
    return dict(output_s=round((match[0]-begin)/1e6,3),late_clocks=len(sig),late_rows=len(tail),
                observed_after_output_s=round((tail[-1][0]-match[0])/1e6,3))

def trial(n,ref,gate,identity):
    r=get("fed-"+n)
    t=r["tv"]
    core=n.startswith("core")
    code="DTS" if core else "DTS_HD"
    path="listen" if n in ("core1","ma1") else "auto" if "auto" in n else "optical"
    changed=path!="listen" and n!="core-quiet1"
    check(t["codec"]==code and t["path"]==path and t["front"]=="com.webos.app.hdmi3" and
          all(s[1]==identity for s in t["signal"]) and t["instance"]==identity,"route "+n)
    check(not r["errors"] and not r["exit"] and not t["guard"] and
          t["errors"]==([STOPS[n]] if n in STOPS else []),"run status "+n)
    check(t["restored"][1:12]==ref["row"][1:12] and t["after"]["front"]==ref["front"] and
          all(t["after"][k]==ref[k] for k in ("menu","cache","services")) and
          all(t["before"][k]==v for k,v in gate.items()),"trial state "+n)
    nhk(r["nhk"])
    recovered="reopen" in t
    source(r["fed"],code,not recovered and changed)
    start=t.get("pause_request",t["events"][0][0] if "events" in t else t["return"])
    result=dict(trial=n,codec=code,path=path,initial=audio(t,t["switch"],start,core))
    if n in ("core1","ma1"):
        check(any(("hd status codec=5 " if core else "hd status codec=7 ") in x and
                  ("adec0-codec=48 " if core else "adec0-codec=51 ") in x and
                  "decoder=0: accepted" in x for x in t["out"]),"decoder status")
    if changed:
        a,b=("external_optical","external_arc") if path=="optical" else ("auto","passThrough")
        ev={k:(ts,v) for ts,k,v in t["events"]}
        check(ev["target"][1][0]==a and ev["return"][1]==ev["settled"][1][0]==b and
              ev["return_reply"][1] and not t["menu_owner"] and
              5e6<=ev["return"][0]-ev["request"][0]<5.6e6,"setting round trip")
        if path=="optical":
            check(any("OPTIC pcm" in x for x in t["out"]) and
                  any(s[4]=="None" for s in t["signal"]),"optical evidence")
    if n in STOPS:
        result["stop"]=STOPS[n]
        if n=="core-quiet1":
            check("events" not in t and t["signal"][-1][9:]==["DTS","48000"],"source close")
        else:
            gap=[s for s in t["signal"] if s[4]=="None" and s[9]=="DTS"]
            check(gap and all(s[2]==t["signal"][0][2]+1 for s in gap),"optical acceptance")
            result["off_clock_hz"]=sorted({int(s[10]) for s in gap})
        return result
    if path=="listen":
        check(t["after"]==t["before"],"listen state")
        return result
    check(t["returned_menu"]==ref["menu"],"settings restored")
    back=ev["return_reply"][0]
    if path=="optical":
        on=next(x[0] for x in t["rows"] if x[0]>back and x[8:10]==["On","0"])
        result["earc_return_s"]=round((on-back)/1e6,3)
    limit=t.get("renew",t["return"])
    stock=gate["ports"].copy()
    stock[2]=STOCK
    settled=[s for s in t["signal"] if back+8e6<s[0]<limit]
    check(limit-back>13e6 and len(settled)>=6 and all(s[3:5]==[STOCK,"eARC"] for s in settled),
          "original EDID on return")
    result["wait_after_setting_s"]=round((limit-back)/1e6,3)
    if not recovered:
        x=get("fed-renew-"+n)
        check(t["after"]==dict(t["before"],ports=stock) and x["before"]["ports"]==stock and
              x["after"]["ports"]==gate["ports"] and x["reply"]["returnValue"] and
              x["fed"]["digest"]==TRIAL,"separate renewal")
        nhk(x["nhk"])
        result["separate_renewal"]=True
        return result
    check(t["stock_after_setting"]==stock and
          t["trial_after_setting"]==t["end_profile"]==gate["ports"] and
          t["after"]==t["before"],"HDMI 3 renewal")
    source(r["before_reset"],"PCM" if "pre_pcm" in r else code,True)
    if "pre_pcm" in r:
        source(r["pre_pcm"],code,False)
        check(t["pause_request"]<t["confirmed_quiet"]<ev["request"][0] and
              any(t["paused"]<s[0]<ev["request"][0] and s[9:]==["PCM","48000"] for s in t["signal"]),
              "PCM control")
        result["pcm_control"]=True
    result["after_source_reopen"]=audio(t,t["reopen"],t["return"],core)
    return result

def evidence():
    ref=get("fed-pre")
    gate=profile(ref)
    out=dict(runs=[],trials=[],restored=verify_stock(ref,["fed-back1","fed-back2","fed-back3","fed-final"]))
    check(ref["profile"]["ports"][2]==STOCK and gate["ports"][2]==TRIAL,"HDMI 3")
    for index,cases in enumerate(CASES,1):
        label=str(index)
        r=get("fed-run"+label)
        c=r["core"]
        d=c["driver"]
        app=c["resident"]
        identity=get("fed-"+cases[0])["tv"]["instance"]
        check(identity and app["same_instance"] and app["driver_log_checks"]>0 and not app.get("fault") and
              not c.get("log_error") and not r["exit"] and not r["errors"],"driver health")
        check((c["errors"][:1]==["encoded audio with eARC off"] if index<3 else not c["errors"]) and
              all(d[k] for k in ("removed","ram_clear","active","ready","requested","restored","unloaded"))
              and d["flags"]==d["flags_after"],"driver rollback")
        check(r["profile"]["temporary"]==gate and r["end"]["restored"] and r["end"]["model_restored"]
              and not r["end"]["alarm"] and r["base"]["before"]==ref["profile"]==r["end"]["final"] and
              r["fed"]==STOCK,"profile rollback")
        nhk(r["nhk"])
        h=get("health-fed"+label)
        check(h["services"]==ref["services"] and h["audiod.service"]==get("health-fed1")["audiod.service"]
              and "NRestarts=0" in h["audiod.service"] and h["ram_clear"] and h["removed"] and
              not h["faults"],"service or kernel health")
        out["runs"].append(dict(session=index,instance=identity,started=r["active"],finished=r["finished"],
            log_checks=app["driver_log_checks"],guard_messages=c["errors"],cleanup_verified=True))
        for n in cases:
            try:out["trials"].append(trial(n,ref,gate,identity))
            except Exception as e:raise ValueError(n+" "+str(e)) from e
    a,b=out["restored"]["fed-back3"],out["restored"]["fed-final"]
    x=read(CUE,"mat-nhk-stock-34")
    f=get("fedora-fed-final")
    check(b[0]-a[0]>10e6 and b[1]==a[1] and f["digest"]==STOCK and f["edid"]==ref["ports"][2] and
          x["moving"] and x["state"]==BASE and x["onn"]["hdmi"]=="stock" and
          x["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"stock playback")
    out["final"]=dict(stock_ports=ref["profile"]["ports"],config_hashes=ref["profile"]["db"],
        menu=ref["menu"],services=ref["services"],audiod=h["audiod.service"],nhk_frames=x["frames"],
        hdmi3_fedora=f["digest"],pcm_observed_s=round((b[0]-a[0])/1e6,3))
    return out

if __name__=="__main__":
    data=evidence()
    dest=HERE/"fedora-results.json"
    if sys.argv[1:]==["--save"]:
        with dest.open("x") as stream:json.dump(data,stream,indent=2)
    if dest.exists():check(json.loads(dest.read_text())==data,"saved summary changed")
    print("Stock restoration and HDMI 3 evidence verified")
    for x in data["trials"]:
        print(x["trial"],x["initial"]["output_s"],x.get("earc_return_s","-"),
              x.get("stop",x.get("after_source_reopen",{}).get("output_s","-")))
