"""Replay saved cable edges through the new control flow without a device connection."""
from types import SimpleNamespace as S
from fedora_probe import get,source,check,profile,TRIAL,STOCK,subprocess
from join_resident import build_join,native_profile
from join_probe import join_monitor

def require(x,s):
    if not x:raise ValueError(s)

def replay(kind,initial):
    ref=get("join-pre")
    gate=profile(ref)
    base=["external_arc","passThrough","on"]
    x=get("cable-"+("live1" if kind=="active" else "bridge1"))
    slot=2 if kind=="active" else 1
    edge=next(i for i,a in enumerate(x["rows"]) if a[1][slot][0]=="0")
    count=x["rows"][edge-1][5]
    s=S(t=x["rows"][edge-1][0][0],levels=(1,1),block=TRIAL,front="3",menu=base,commits=[],
        notes=[],count=count,caps=gate["connected"],out=x["rows"][edge-1][3])
    def snapshot():
        obj=dict(gate,front="com.webos.app.hdmi3",absent=False,edid=True,menu=ref["menu"],services=ref["services"],cache=ref["cache"])
        obj["ports"]=gate["ports"][:2]+[s.block]+gate["ports"][3:]
        return obj
    def write(p,b,h):
        require(p==3 and b=="trial" and h and s.levels==(1,1) and s.front=="3" and s.menu==base,"wrong update")
        s.commits.append(s.t)
    tracker=dict(identity=x["ready"][1],trial_seen=s.t,selected="3",menu=base,
                 previous_detail={"hd_status_accepts":count})
    g=dict(CLOCK=lambda:s.t,notify=lambda k,v:s.notes.append(v),require=require,
           output_ports=lambda:s.out,menu_result=lambda:(s.t,s.menu,s.front),REF=ref,GATED=gate,
           controls=snapshot,read_state=lambda:s.row,receiver=lambda:s.caps,edid_digest=lambda p:s.block,
           statnum=lambda k:s.count,subprocess=subprocess,service_update=write,sampler=S(detached=False),
           MODULE="earc_route",os=S(stat=lambda p:S(st_ino=x["ready"][1])),dynamic_target=lambda x:None,
           FED_ORIG=STOCK,FED_TRIAL=TRIAL,TRIAL="trial",BLOCKS={"trial":"trial"})
    g.update(native_profile(ref))
    exec(source("renew_edid_tv.py")+"\n"+source("join_route_tv.py"),g)
    g["cable_levels"]=lambda:s.levels
    data={}
    def step(delay=0):
        s.t+=delay
        return g["idle_sample"](tracker,data,s.row,{"hd_status_accepts":s.count})
    def decline(fn):
        try:fn()
        except ValueError:return
        raise AssertionError("invalid input accepted")
    s.row=x["rows"][edge-1][0]
    check(not step(),"normal baseline")
    for r in x["rows"][edge:]:
        s.row,s.out=r[0],r[3]
        s.t=s.row[0]
        s.levels=tuple(int(r[1][j][0]) for j in (2,1))
        if kind=="orei":s.menu=["tv_speaker","passThrough","on"]
        check(step(),"monitoring during physical loss")
    s.front=""
    check(step(800000) and not s.commits and "unknown" in tracker["physical"],"foreground transition")
    s.front="other" if kind=="active" else "3"
    check(step(1500000) and "unknown" not in tracker["physical"],"app arrived")
    check(step(70000000) and not s.commits,"idle")
    s.count+=1
    decline(step)
    s.count-=1
    s.levels=(1,1)
    s.row,s.out=x["rows"][edge-1][0],x["rows"][edge-1][3]
    s.block=initial
    check(step(3000000) and not s.commits,"waiting for operator")
    code=b"A\n" if kind=="active" else b"B\n"
    decline(lambda:g["permit_rejoin"](tracker,b"B\n" if kind=="active" else b"A\n"))
    g["permit_rejoin"](tracker,code)
    check(step(3000000) and not s.commits,"no repair on Home or speakers")
    s.menu=base
    s.front="3"
    s.caps=[]
    for _ in range(5):step(850000)
    check(not s.commits and "physical" in tracker,"changed receiver")
    s.caps=gate["connected"]
    for _ in range(6):
        if "physical" not in tracker:break
        step(800000)
    check(len(s.commits)==int(initial==STOCK),"once only")
    s.block=TRIAL
    for _ in range(5):
        if "physical" not in tracker:break
        step(800000)
    check("physical" not in tracker and not g["sampler"].detached and s.notes[-1][1]=="rejoined","completion")
    check(g["application_idle"]("other",base) and g["application_idle"]("3",["tv_speaker","passThrough","on"]),"idle states")
    s.menu=["tv_speaker","passThrough","on"]
    s.row=x["rows"][edge-1][0].copy()
    s.row[8:10]=["Off","1"]
    s.out=[0,None,["0","0","1"]]
    check(step(1000000) and step(20000000) and g["sampler"].detached and "physical" not in tracker,"speaker idle")
    print(kind,initial[:8],"verified",len(s.commits),"announcement updates")
def main():
    g=native_profile(get("join-pre"))
    g.update(require=require,GATED=profile(get("join-pre")))
    exec(source("join_route_tv.py"),g)
    x=get("join-read-live1")["ctrl"]
    st={"physical":{"mode":"orei"}}
    check(g["lg_rebuilt"](st,x),"actual LG template capture")
    for field in ("ports","connected","db"):
        try:g["lg_rebuilt"](st,dict(x,**{field:[]}))
        except ValueError:continue
        raise AssertionError("accepted unrelated change")
    for k in ("active","orei"):
        join_monitor(k)
        for b in (STOCK,TRIAL):replay(k,b)
    print("compiled",len(build_join()[0]))
if __name__=="__main__":main()
