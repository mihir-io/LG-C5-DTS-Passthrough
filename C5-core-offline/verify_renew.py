"""Read-only offline verification of the return trials and the stock state."""
import json, sys, re
from verify_fedora import audio, source, get, BASE, LINK, TRIAL, STOCK, profile, verify_stock, read, CUE, HERE, check
from renew_source import AUTO, OPT, automatic_player
from renew_probe import passive
from renew_resident import prepare
from core_peer import checked

def nhk(r):
    status,(a,b),port=r["nhk"]
    check(status["app"]=="NHK" and status["started"]>=1 and b>a>0 and port==LINK and
          all(status[k]==BASE[k] for k in ("mode","formats")),"NHK")

def peer(r,codec):
    x=r["fed"]
    v=x["events"]
    start=[i for i,a in enumerate(v) if a[0]=="ready"]
    end=[i for i,a in enumerate(v) if a[0]=="done"]
    check(len(start)==len(end)==2 and start[0]==0 and end[0]<start[1]<end[1]==len(v)-1,"player sessions")
    for i in (0,1):
        source(dict(x,events=v[start[i]:end[i]+1]),codec,i==0)
    rows=[q[1] for k,q in v if k=="edid"]
    check(STOCK in rows and rows[-1]==TRIAL and rows.count(TRIAL)==1,"source did not see new capabilities")
    return rows

def time_of(line):
    m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
    return int(m[1])*1000000+int(m[2])

def round_trip(tag,session,ref):
    r=get("fed-renew-"+tag)
    t=r["tv"]
    core=tag.startswith("core")
    mode="optical" if "-o" in tag else "auto"
    codec="DTS" if core else "DTS_HD"
    rate="48000" if core else "192000"
    other=OPT if mode=="optical" else AUTO
    menu="external_optical" if mode=="optical" else "auto"
    check(t["path"]==mode and t["codec"]==codec and not t["errors"] and not r["errors"] and
          not r["exit"] and t["guard"]==t["menu_owner"]==0,"trial")
    check(r["code"]==checked(passive(codec,mode)) and r["source"]==checked(automatic_player(codec)),
          "observer or player changed")
    nhk(r)
    digests=peer(r,codec)
    check(t["before"]==t["after"] and t["menu"]==t["returned_menu"]==ref["menu"] and
          t["restored"][1:12]==ref["row"][1:12] and t["front"]=="com.webos.app.hdmi3" and
          all(t["before"][k]==v for k,v in profile(ref).items()),"route or menu")
    ev={k:(ts,v) for ts,k,v in t["events"]}
    start=ev["request"][0]
    back=ev["return_reply"][0]
    check(ev["target"][1][0]==menu and ev["return_reply"][1] and
          5e6<ev["return"][0]-start<5.6e6,"setting readback")
    first=audio(t,t["switch"],start,core)
    signals=t["signal"]
    identity=t["instance"]
    check(identity and all(s[1]==identity for s in signals) and
          signals[-1][2]==signals[0][2]+2 and signals[-1][3]==TRIAL,"driver or count")
    events=[x for x in session["edid_events"] if start<=x[0]<t["return"]]
    check([v[1] for v in events]==["armed","settling","send","ack","verified"],"one refresh")
    sent=events[2][0]
    check(events[0][2]==[mode,other] and events[1][2]==[mode,STOCK] and
          events[2][2][:2]==[mode,identity] and sent-events[2][2][3]>=1450000 and
          events[2][2][2][3][0]=="On" and
          any(s[3]==other for s in signals if start<s[0]<back) and
          any(s[3:5]==[STOCK,"eARC"] for s in signals if back<s[0]<sent),
          "displacement or receiver")
    out=[time_of(s) for s in t["out"] if "eARC Output Format : 1, "+rate in s and time_of(s)>back]
    check(len(out)==1 and out[0]>events[-1][0],"fresh encoded eARC event")
    last=audio(t,out[0]-1000000,t["return"],core)
    check(last["observed_after_output_s"]>=7 and last["late_clocks"]>=7,"insufficient stable playback")
    e=t["ports_seen"]
    rel=lambda n:round((n-back)/1e6,3)
    result=dict(tag=tag,instance=identity,codec=codec,setting=mode,source_saw_intermediate=other in digests,
                initial_output_s=first["output_s"],update_after_return_s=rel(sent),
                verified_after_return_s=rel(events[-1][0]),encoded_after_return_s=rel(out[0]),
                held_s=last["observed_after_output_s"],late_clocks=last["late_clocks"],late_samples=last["late_rows"])
    if mode=="optical":
        records=[v for v in e if start+1e6<v[0]<back-300000]
        check(len(records)>10 and all(x[1][0:6]==["1","1","1","0","PCM","1"] and
              x[2][0:3]==["0","0","1"] and x[3][0]=="Off" for x in records),"Optical PCM or mute")
        check(any("OPTIC pcm" in line for line in t["out"]) and any("ARC pcm" in line for line in t["out"]),
              "stock output callbacks")
        w,=[w for w in session["core"]["optical_counters"] if start<w["start"]<back]
        checks=w["changes"]
        check("rejected" not in w and w["samples"]>=80 and len({x[1][-1] for x in checks})==1 and
              all(0<=a-b<=cap for a,b,cap in zip(checks[-1][1],checks[0][1],(3,12,9,0))) and
              all(0<=a-b<=cap for (_,s),(_,u) in zip(checks,checks[1:]) for a,b,cap in
                  zip(u,s,(1,5,8,0))),"off counter")
        proof=[x for x in session["core"]["resident"].get("input_only",[]) if start<=x[0]<=sent]
        if core:
            check(proof and all(x[6][3][0]=="Off" and x[5]>start and x[-1]==checks[0][1][-1] for x in proof),
                  "stale optical evidence")
            opt=[x for x in proof if x[1]=="external_optical"]
            check(opt and all(x[6][1][:6]==["1","1","1","0","PCM","1"] and
                  x[6][2][:3]==["0","0","1"] for x in opt),"unexpected optical audio")
            if tag=="core-o9":
                check(all(x[2:5]==["0","0","0"] for x in opt),"no zero-clock coverage")
            if tag=="core-o9b":
                check(all(x[2]=="48000" and min(map(int,x[3:5]))>0 for x in opt),"no live clock coverage")
            join,=[v for v in session["core"]["resident"]["joins"] if back<v[0]<sent]
            check(join[2][0][2]=="Off" and join[2][-1][2]=="On" and join[3][0]<sent
                  and join[-1]==checks[0][1][-1],"EDID sent before confirmed hardware return")
        result.update(port_checks=len(records),off_samples=w["samples"],verified_input_only=len(proof),
                      arc_on_after_return_s=rel(next(x[0] for x in e if x[0]>back and x[3][0]=="On" and x[2][2]=="0")))
    return result

def session_record(label,ref):
    r=get("fed-auto"+label)
    nhk(r)
    c=r["core"]
    d=c["driver"]
    check(not r["errors"] and r["exit"]==0 and r["base"]["before"]==r["end"]["final"]==ref["profile"]
          and r["end"]["restored"] and r["end"]["model_restored"] and r["end"]["alarm"]==0 and
          r["fed"]==STOCK and d["removed"] and d["ram_clear"] and d["flags"]==d["flags_after"],"cleanup "+label)
    if "active" in r:
        check(all(d[k] for k in ("active","ready","restored","requested","unloaded")) and
              c["resident"]["same_instance"] and c["resident"]["driver_log_checks"]>0 and
              not c["resident"].get("fault") and not c.get("log_error"),"driver lifecycle "+label)
    return dict(label=label,start=r["utc"],end=r["finished"],active="active" in r,
                errors=c["errors"],cleanup_verified=True)

def evidence(n,tags):
    ref=get("renew-pre")
    session=get("fed-auto"+str(n))
    live=session["core"]["resident"]
    check(session["session"]==checked(prepare()[0]) and not session["core"]["errors"] and
          live["edid_events"]==session["edid_events"] and len(live["edid_events"])==5*len(tags),
          "resident recovery history")
    rounds=[round_trip(tag,session,ref) for tag in tags]
    check(len({t["instance"] for t in rounds})==1 and
          len({(t["codec"],t["setting"]) for t in rounds})==4,"case coverage")
    history=[session_record(str(i),ref) for i in range(1,n+1) if (HERE/"build"/"advertise"/("fed-auto%d.json"%i)).exists()]
    final=verify_stock(ref,["renew-six","renew-back","renew-final"])
    a,b=final["renew-back"],final["renew-final"]
    h=get("health-renew-end")
    f=get("fedora-renew-final")
    last=read(CUE,"mat-nhk-stock-36")
    check(b[0]-a[0]>10e6 and a[1]==b[1] and h["removed"] and h["ram_clear"] and not h["faults"]
          and h["services"]==ref["services"] and h["audiod.service"]==get("health-renew-pre")["audiod.service"]
          and "NRestarts=0" in h["audiod.service"] and f["edid"]==ref["ports"][2] and f["digest"]==STOCK,
          "restored hardware")
    check(last["state"]==BASE and last["moving"] and last["onn"]["hdmi"]=="stock" and
          last["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"stock NHK")
    return dict(session=n,rounds=rounds,history=history,health_checks=live["driver_log_checks"],
                restored=final,stock_hashes=ref["profile"]["db"],ports=ref["profile"]["ports"],
                frames=last["frames"],audio_service=h["audiod.service"])

if __name__=="__main__":
    data=evidence(9,("core-o9","core-a9","ma-a9","ma-o9","core-o9b"))
    dest=HERE/"recovery-results.json"
    if sys.argv[1:]==["--save"]:
        with dest.open("x") as fp:json.dump(data,fp,indent=2)
    if dest.exists():check(json.loads(dest.read_text())==data,"saved results changed")
    print("Recovery and cleanup verified",data["health_checks"])
    for x in data["rounds"]:print(x)
