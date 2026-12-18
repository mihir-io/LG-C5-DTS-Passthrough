"""Read saved HDMI 1 trials only. No device I/O."""
import json
from verify_resident_port import verify_stock,session_check,read,CUE,LOG,check
from verify_renew import time_of
from plex_resident import LINK,TRIAL_LINK,BASE
from plex_retry import AUTO,OPT,prepared
from resident_pair import playing

def get(name):return read(LOG,name)
def run(tag):return read(CUE,"dts-eim-"+tag)
def trial(tag,mode,i=1):return get("eim-%s-plex-%s-%02d"%(tag,mode,i))
def seconds(t):return round(t/1e6,3)
def frames(x):return 0<x[0]<x[1]

def lock(t,end):
    lines=[(time_of(s),s) for s in t["out"] if t["start"]<=time_of(s)<end]
    accept=[at for at,s in lines if "hd status codec=7" in s and "accepted" in s]
    status=[at for at,s in lines if "eARC Output Format : 1, 192000" in s]
    callback=[at for at,s in lines if "ARC ??? 8 ch" in s and "192000 Hz" in s]
    check(len(status)==1 and any(0<status[0]-a<300000 for a in accept)
          and any(0<x-status[0]<10000 for x in callback),"encoded eARC")
    sig=[p for p in t["signal"] if status[0]<p[0]<end]
    check(len(sig)>=2 and all(p[1]==t["instance"] and p[2]==t["signal"][0][2]+1 and
          p[3:7]==[TRIAL_LINK,"eARC","1","1"] and int(p[7])>0 and int(p[8])>0 and p[9:]==["DTS_HD","192000"]
          for p in sig),"HDMI clock and driver")
    rows=[r for r in t["rows"] if status[0]<r[0]<end]
    check(len(rows)>=5 and all(r[1:5]==["DTS_HD","192000","HDMI_PORT3","1"]
          and r[7:10]==["0","On","0"] for r in rows),"active unmuted HDMI 1")
    return dict(accepted=accept[0],encoded=status[0],held=seconds(rows[-1][0]-status[0]),
                underflow_change=int(rows[-1][-1])-int(rows[0][-1]))

def entered(r):
    t=r["natural"]
    e={k:(ts,v) for ts,k,v in t["events"]}
    req=e["request"][0]
    check(t["menu_owner"]==0 and e["target"][1][0]==("external_optical" if r["mode"]=="optical" else "auto")
          and e["return_reply"][1] and 5000000<=e["return"][0]-req<5600000,"setting")
    check(playing(r["playing"],"DTS_HD") and frames(r["frames"]),"Plex before setting")
    return (req,e["return_reply"][0],lock(t,req))

def completed(tag,mode,i,follow):
    s=run(tag)
    r=trial(tag,mode,i)
    a,b,f=entered(r)
    t=r["natural"]
    x=r["assisted"]
    dev=t["instance"]
    check(not r["errors"] and r["exit"]==0 and r["session"]["session"]==s["session"]
          and r["start"]["inode"]==dev and t["returned_menu"]==t["menu"],"session or menu")
    for stage in (t,x):
        check(not stage["errors"] and stage["verified"]["inode"]==dev and
              all(p[1]==dev for p in stage["signal"]) and stage["signal"][-1][3:6]==[TRIAL_LINK,"eARC","1"]
              and stage["rows"][-1][8:10]==["On","0"],"driver continuity")
    events=[e for e in s["core"]["resident"]["edid_events"] if a<=e[0]<=t["end"]]
    check([e[1] for e in events]==["armed","settling","send","ack","verified"]
          and events[0][2]==[mode,OPT if mode=="optical" else AUTO]
          and events[2][2][:2]==[mode,dev] and events[2][2][2][3][0]=="On"
          and events[1][2]==[mode,LINK],"one controlled update")
    check(all(v[2]==t["signal"][-1][2] for u in (t,x) for v in u["signal"] if v[0]>=a)
          and not any("eARC Output Format : 1," in l for u in (t,x) for l in u["out"] if time_of(l)>a),
          "unexpected encoded output after pause")
    check(r["natural_frames"][0]==r["natural_frames"][1] and r["natural_frames"][0]>0
          and all(v["state"]=="PAUSED" and v["plex"] and v["hdmi"]=="trial" and not v["outputs"]
          for v in r["natural_onn"][-4:]),"natural pause")
    check(frames(r["assisted_frames"]) and len(r["assisted_onn"])>=10 and
          all(v["state"]=="PLAYING" and v["plex"] and not v["outputs"] and v["active"]==0
              and v["hdmi"]=="trial" for v in r["assisted_onn"]),"single Play")
    check(frames(r["nhk"]["frames"]) and r["nhk"]["state"]["app"]=="NHK" and
          r["nhk"]["observation"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK between tests")
    if mode=="optical":
        check(any(z[1][:5]==["1","1","1","0","PCM"] and z[2][:3]==["0","0","1"] and z[3][0]=="Off"
                  for z in t["ports_seen"] if a<z[0]<b),"physical Optical")
        join=next(q[0] for q in t["rows"] if q[0]>b and q[8:10]==["On","0"])
        check(any(q[8]=="Off" for q in t["rows"] if a<q[0]<b) and join<events[2][0],"eARC join")
    else:
        check(all(q[8]=="On" for q in t["rows"]),"Auto dropped eARC")
        join=b
    followup=r["reopened"] if follow is None else follow["natural"]
    end=followup["end"] if follow is None else followup["events"][0][0]
    recovered=lock(followup,end)
    check(followup["instance"]==dev and followup["signal"][0][2]==t["signal"][-1][2]
          and followup["start"]>x["end"],"new DTS-HD acceptance on same driver")
    if follow is None:
        check(not followup["errors"] and followup["verified"]["inode"]==dev
              and frames(r["reopened_frames"]) and all(playing(v,"DTS_HD") for v in r["reopened_onn"][-3:])
              and max(r["screen_differences"])<.16,"direct resume")
    return dict(session=tag,mode=mode,trial=i,inode=dev,return_s=seconds(join-b),
                edid_s=seconds(events[-1][0]-b),paused_checks=sum(v["state"]=="PAUSED" and
                v["hdmi"]=="trial" for v in r["natural_onn"]),play_checks=len(r["assisted_onn"]),
                reopened=recovered)

def verify():
    pre=get("plex-pre")
    checks=verify_stock(pre,["plex-back41","plex-back42","plex-back43","plex-back44","plex-final"])
    for name in checks:
        edid=get(name)["edid"]
        for k in ("data","deviceInfo"):
            def canonical(a):return sorted(json.dumps(e,sort_keys=True) for e in a[k])
            check(canonical(edid)==canonical(pre["edid"]),"profile controls")
    for tag in ("41","42","43","44","45"):
        s=run(tag)
        d=s["core"]["driver"]
        e=s["end"]
        check(s["tv_exit"]==0 and s["clean"] and s["hdmi_back"] and s["after"]["formats"]==BASE["formats"]
              and d["removed"] and d["ram_clear"] and d["restored"] and d["flags_after"]==d["flags"]
              and e["model_restored"] and not e["alarm"] and e["restored"] and e["final"]==pre["profile"],"rollback "+tag)
    first=get("health-plex-pre")
    for k in ("back41","back42","back44","end"):
        x=get("health-plex-"+k)
        check(x["removed"] and x["ram_clear"] and not x["faults"] and
              all(x[z]==first[z] for z in ("services","processes","audiod.service","settingsservice.service"))
              and all(p[1]==["external_arc","passThrough","on"] for p in x["menu"]),"services")
    for i in ("37","38"):
        x=read(CUE,"mat-nhk-stock-"+i)
        check(x["state"]==BASE and frames(x["frames"]) and x["onn"]["hdmi"]=="stock"
              and x["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK baseline")
    owner=run("45")
    result=session_check(owner,pre,True)
    check(result["session_hash"]==prepared()[0]["session"] and
        not owner["core"]["resident"].get("fault") and not owner["core"].get("log_error"),"tested monitor")
    print("Stock menu, four EDIDs, cache, model, DB hashes and service continuity verified. NHK moving with stereo PCM.")
    print("Final driver seconds",result["seconds"],"counters",
          [(w["samples"],len(w.get("retry_evidence",[]))) for w in owner["core"]["optical_counters"]])
    for t in ("41","42","44"):
        z=trial(t,"optical")
        entered(z)
        check("stop_clock" in run(t)["core"] and "verified" not in z["natural"],"expected aborted guard")
    items=[("41","auto",1,trial("41","optical")),("45","optical",1,trial("45","optical",2)),
           ("45","optical",2,trial("45","auto")),("45","auto",1,None)]
    records=[]
    for args in items:
        v=completed(*args)
        print(v)
        records.append(v)
    check(len({r["inode"] for r in records[1:]})==1,"unexpected module reload")
    return records

def direct_hd(v):
    return v["active"]>0 and any(o[0]=="DTS_HD" for o in v["outputs"])

def incoming(p):
    # Input evidence must not depend on an open decoder, an accepted output
    # status, a successful EDID update, or the state of the eARC transmitter.
    return (p[5:7]==["1","1"] and int(p[7])>0 and int(p[8])>0
            and p[9:]==["DTS_HD","192000"])

def check_stream(t,source,end):
    sig=[p for p in t["signal"] if p[0]<end and incoming(p)]
    if not sig:
        check(not source,"Onn reports DTS-HD but HDMI input is unconfirmed. Inspect the link.")
        return None
    check(len(sig)>=2,"isolated input sample needs review")
    result=lock(t,end)
    check(not any(result["encoded"]<time_of(s)<end and "eARC Output Format : 0," in s
                  for s in t["out"]),"encoded output dropped while monitoring the stream")
    check(result["underflow_change"]==0,"underflow count changed during locked DTS-HD")
    return result

def verify_c5():
    """Review the recorded HDMI 1 starts independently of any expected player behavior."""
    starts=skipped=interrupted=0
    records=sorted(LOG.glob("eim-4[1-5]-plex-*-*.json"))
    check(len(records)==7,"incomplete HDMI 1 recording set")
    for path in records:
        r=get(path.stem)
        t=r["natural"]
        ev={k:ts for ts,k,_ in t["events"]}
        check(check_stream(t,direct_hd(r["playing"]),ev["request"]) is not None,
              "no confirmed starting signal")
        starts+=1
        if not t.get("verified"):
            interrupted+=1
        # A spontaneous post-return signal would be a separate stream.
        # Never include the pre-change acceptance as proof of its output.
        back=ev["return_reply"]
        tail=dict(t,signal=[p for p in t["signal"] if p[0]>=back],
                  rows=[a for a in t["rows"] if a[0]>=back],start=back)
        if tail["signal"]:
            stop=t.get("end",tail["signal"][-1][0]+1)
            if check_stream(tail,any(direct_hd(v) for v in r["natural_onn"][-3:]),stop):
                starts+=1
        for phase in ("assisted","reopened"):
            if phase not in r:continue
            window=r[phase]
            if check_stream(window,any(direct_hd(v) for v in r[phase+"_onn"]),window["end"]):
                starts+=1
            else:skipped+=1
    print("Confirmed DTS-HD starts with encoded eARC output",starts)
    print("Playback commands without a DTS-HD stream, excluded",skipped)
    print("Interrupted Optical trials, recovery unproven",interrupted)

if __name__=="__main__":
    import sys
    if sys.argv[1:]==["--c5-only"]:verify_c5()
    else:verify()
