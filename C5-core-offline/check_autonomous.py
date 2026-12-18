"""Replay the actual Home and speaker states, without a TV or a player connection."""
from types import SimpleNamespace as S
from autonomous_resident import assemble,routes
from autonomous_source import source_program
from join_resident import native_profile
from fedora_probe import source,get,check,profile,TRIAL,STOCK,subprocess
from renew_source import OPT, AUTO
from hashlib import sha256

def require(x,s):
    if not x:raise ValueError(s)

def replay(mode,hold,other=False,latest=False):
    ref=get("autonomous-pre")
    names=("auto3","auto2") if latest else ("join3b","join2c")
    x=get("cable-"+names[mode=="orei"])
    rows=x["rows"]
    index=2 if mode=="active" else 1
    loss=next(j for j,z in enumerate(rows) if z[1][index][0]=="0")
    back=next(j for j,z in enumerate(rows) if j>loss and z[1][index][0]=="1")
    s=S(t=rows[loss-1][0][0],front="com.webos.app.hdmi3",menu=ref["menu"],ops=[],notes=[],
        levels=(1,1),row=rows[loss-1][0],out=rows[loss-1][3],count=rows[loss-1][5])
    base=["external_arc","passThrough","on"]
    gate=profile(ref)
    ctrl=get("join-read-live2")["ctrl"] if mode=="orei" else dict(gate,front=s.front,absent=False,
        services=ref["services"],menu=s.menu,cache=ref["cache"],edid=True)
    def control(k,v):
        s.ops.append((k,v))
        s.menu=dict(s.menu,**{k:v})
        if k=="soundOutput":s.menu["prevSoundOutput"]="tv_speaker"
        return True
    def launch(k,v):
        s.ops.append((k,v))
        s.front="com.webos.app.hdmi"+str(v)
        return {"ok":True}
    def port():
        return "3" if s.front=="com.webos.app.hdmi3" else ("other" if s.front else "")
    g=dict(require=require,CLOCK=lambda:s.t,notify=lambda k,v:s.notes.append(v),foreground=lambda:s.front,
        read_state=lambda:s.row,menu_result=lambda:(s.t,[s.menu["soundOutput"],"passThrough","on"],port()),
        sound_items=lambda:s.menu,lg_app=launch,output_ports=lambda:s.out,statnum=lambda k:s.count,os=S(stat=lambda p:S(st_ino=7)),
        sampler=S(detached=False),edid_digest=lambda n:TRIAL,controls=lambda:ctrl,receiver=lambda:gate["connected"],
        REF=ref,GATED=gate,MODULE="earc_route",FED_ORIG=STOCK,FED_TRIAL=TRIAL,dynamic_target=lambda e:None,
        subprocess=subprocess,**native_profile(ref))
    exec(source("renew_edid_tv.py")+"\n"+routes(hold),g)
    g.update(cable_levels=lambda:s.levels,write_menu=control)
    st=dict(identity=7,trial_seen=s.t,selected="3",menu=base,previous_detail={"hd_status_accepts":s.count})
    def sample():
        return g["idle_sample"](st,{},s.row,{"hd_status_accepts":s.count})
    check(not sample(),"baseline")
    for i in range(loss,back+1):
        row,p,_,s.out,*_=rows[i]
        s.row=row
        s.t=row[0]
        s.levels=(int(p[2][0]),int(p[1][0]))
        if latest:
            state=next(sig for sig in reversed(x["signal"]) if sig[0]<=s.t)
            s.front,s.menu=state[1],dict(state[4])
        elif mode=="active":
            age=s.t-rows[loss][0][0]
            if age>2100000:s.front="com.webos.app.home"
            elif age>1000000:s.front=""
        else:s.menu=dict(ref["menu"],soundOutput="tv_speaker",prevSoundOutput="external_arc")
        sample()
    check(not s.ops,"premature recovery")
    if other:s.front="another.video.app"
    gap=st["physical"]
    if hold:
        s.t+=25000000
        check(sample() and not s.ops,"hold")
        gap["acknowledged"]=s.t
    for i in range(18):
        s.t+=800000
        if s.ops and i>5:s.row,s.out=rows[-1][0],rows[-1][3]
        if "physical" not in st:break
        sample()
    if other:check(not s.ops and "physical" in st,"interfered with another app")
    else:
        check(s.ops==([("launch",3)] if mode=="active" else
            [("soundOutput","external_arc"),("prevSoundOutput","tv_external_speaker")]),"single recovery")
        check("physical" not in st and s.notes[-1][1]=="rejoined","recovery incomplete")
    return len(s.ops)

def source_replay(code, tag, hold, lose_lease=False):
    # Run only the generated waiting function on the saved EDID timeline. No ALSA.
    trace,=get("cable-"+tag)["fed"]
    timeline=[v for k,v in trace["events"] if k=="edid"]
    last=timeline[-1][0]
    s=S(t=0,allow=False,opened=[],notes=[])
    def poll(r,w,x,delay):
        s.t+=delay
        return (r if not lose_lease else [],[],[])
    def read(fd,size):
        if hold and not s.allow and s.t>=last+2:
            s.allow=s.t
            return b"C"
        return b"K"
    def link():
        return next((h for t,h in reversed(timeline) if t<=s.t),timeline[0][1])
    g=dict(time=S(monotonic=lambda:s.t),select=S(select=poll),os=S(read=read),
           TEST_HOLD=hold,must=require,link=link,EDID=TRIAL,REDUCED=(STOCK,OPT,AUTO),
           TRANSIENT=(sha256(b"").hexdigest(),STOCK,OPT,AUTO),
           msg=lambda k,v:s.notes.append(k),device=lambda:s.opened.append(s.t))
    logic=code[code.index("def wait_for_port():"):code.index('if __name__=="__main__":')]
    exec(logic,g)
    ok=g["wait_for_port"]()
    if lose_lease:
        check(not ok and not s.opened,"source reopened without lease")
        return
    wait=8 if tag=="auto2" else 1.6
    check(ok and len(s.opened)==1 and s.notes[-1]=="reopening" and
          s.notes.count("operator")==int(hold) and
          wait<=s.opened[0]-max(last,s.allow)<wait+.3,"source delay or hold")

def main():
    for hold in (False,True):
        for latest in (False,True):
            print("hold",hold,"latest",latest,[(mode,replay(mode,hold,False,latest),
                  replay(mode,hold,True,latest)) for mode in ("active","orei")])
        code=source_program(hold).decode("ascii")
        for tag in ("auto3","auto2"):
            for loss in (False,True):source_replay(code,tag,hold,loss)
        print("supervisor and player",len(assemble(hold)[0]),len(code))
if __name__=="__main__":main()
