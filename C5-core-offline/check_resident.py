"""Replay previous C5 transitions and check fail-closed behavior without devices."""
from pathlib import Path
import json,re
import resident_watch as live
HERE=Path(__file__).resolve().parent
ARC="external_arc"
OPT="external_optical"
def require(ok,why):
    if not ok:raise ValueError(why)
def exercise():
    live.require=require
    sample=live.resident_classify
    recordings=json.loads((HERE/"sound-recovery-live.json").read_text())
    old=json.loads((HERE/"vlc-ma-live.json").read_text())
    switch=json.loads((HERE/"input-switch-live.json").read_text())
    def feed(s,row,front="1",out=ARC,dso="passThrough",t=None):
        return sample(s,row,(out,dso,"on"),front,t or row[0])[0]
    n=0
    for kind in ("truehd","dtshd"):
        state={}
        for path in ("auto","optical"):
            tv=recordings[kind+"-"+path]["tv"]
            # Interpret the command as selected from its success reply.
            first,back=[v[0] for v in tv["events"] if v[1] in ("reply","return_reply")]
            phases=[]
            for row in tv["rows"]:
                during=first<=row[0]<back
                phases.append(feed(state,row,out=OPT if during and path=="optical" else ARC,
                                dso="auto" if during and path=="auto" else "passThrough"))
                n+=1
            if path=="optical":require("optical" in phases and "restoring ARC" in phases,"detour")
        tour=switch[kind]["tv"]
        l,r=[v[0] for v in tour["events"] if v[1]=="request"]
        for row in tour["rows"]:
            feed(state,row,front="2" if l<=row[0]<r else "1")
            n+=1
    state={}
    for row in old["first"]["trial"]["core"]["samples"][-7:]:
        feed(state,row,front="2" if row[3]!="HDMI_PORT3" else "1")
        n+=1
    inactive=row.copy()
    require(feed(state,inactive,"2",t=row[0]+3600000000)=="away","long switch")
    rows=recordings["first_auto_session"]["core"]["samples"]
    for row in rows:
        feed(state,row)
        n+=1
    idle=next(x for x in rows if x[1]=="NO_AUDIO" and x[4]=="0")
    require(feed({},idle,t=idle[0]+3600000000)=="idle","long stop")
    opt=next(s for s in recordings["dtshd-optical"]["tv"]["rows"] if s[8:10]==["Off","1"])
    active=next(s for s in rows if s[1]=="DTS_HD" and s[4]=="1")
    for _ in range(4):
        require(feed(state,opt,out=OPT)=="optical","optical")
        require(feed(state,opt,out=OPT,t=opt[0]+3600000000)=="optical","long optical")
        require(feed(state,active,t=opt[0]+3605000000)=="DTS-HD","HD return")
    def reject(s,r,out,t=None):
        try:feed(s,r,out=out,t=t)
        except ValueError:return
        raise ValueError("failed to stop")
    reject({},active,OPT)
    reject({},active,"tv_speaker")
    reject({},opt,ARC)
    for i,val in [(9,"0"),(1,"DTS_HD"),(8,"unknown")]:
        q=opt.copy()
        q[i]=val
        reject({},q,OPT)
    q=active.copy()
    q[3]="HDMI_PORT2"
    reject({},q,ARC)
    ret=opt.copy()
    ret[9]="0"
    state={"saw_optical":True}
    feed(state,ret,t=100)
    reject(state,ret,ARC,16000100)
    live.re=re
    live.resident_since=5000000
    require(not live.resident_faults("[ 4.800000] earc_route: unloaded\n[ 5.500000] earc_route: hd status accepted"),"old event")
    for msg in ["earc_route: unloaded","Oops: audio","earc_route: FAILED","Kernel panic"]:
        require(live.resident_faults("[ 5.123456] "+msg),"driver health")
    inactive=idle.copy()
    inactive[3:5]=["HDMI_PORT3","1"]
    st={}
    def classify_gap(row,t,front="1"):
        phase=sample(st,row,(ARC,"passThrough","on"),front,t)
        return live.resident_gap(st,phase,t)[0]
    require(classify_gap(inactive,1)=="idle","temporary loss")
    require(classify_gap(inactive,3000001)=="no HDMI audio with running decoder","unlocked")
    require(classify_gap(inactive,4000000,"2")=="away" and "gap_since" not in st,"inactive source")
    require(classify_gap(active,5000000)=="DTS-HD","reacquired")
    inactive[4]="0"
    require(classify_gap(inactive,6000000)=="idle" and live.resident_poll(st,7000000)==.12,"short starts")
    require(live.resident_poll(st,12000000)==.78 and classify_gap(inactive,200000000)=="idle","stopped")
    require(classify_gap(active,201000000)=="DTS-HD","returned")
    print(n,"recorded rows. Extended idle and input absence, repeated Optical, route faults and log checks passed.")
if __name__=="__main__":exercise()
