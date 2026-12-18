"""Check the observed display variants and the conditions for any return action offline."""
from display_owner import *
from display_probe import video_observer
from pc_probe import pc_observer
from types import SimpleNamespace as S

def simulate(mode,kind):
    b=assemble_display()[0].decode("ascii")
    graph=profiles()
    away,alt,alt_dts=graph[mode]
    state=S(block=alt_dts,choice=away,time=5000000,count=2,lines=(1,1))
    log=[]
    g=dict(CLOCK=lambda:state.time,DISPLAY_PROFILES=graph,DISPLAY_NORMAL=("on","4k"),NORMAL=1,
           JOIN_CANARY=["external_arc","passThrough","on"],FED_TRIAL=TRIAL,FED_ORIG=STOCK,
           edid_digest=lambda p:state.block,cable_levels=lambda:state.lines,read_option=lambda:1,
           foreground=lambda:"3",HDMI_THREE="3",require=check,GATED={"connected":1},receiver=lambda:1,
           statnum=lambda k:state.count,output_ports=lambda:[0,0,["1","1","0"]],values=lambda k:{"N":"1","CTS":"1"},
           sleep_note=lambda *a:log.append(a[2]),rejoin_when_ready=lambda *a:log.append("check") or True)
    exec(b[b.index("def display_idle("):b.index("def resident_sample(")],g)
    g["display_choice"]=lambda:state.choice
    st=dict(identity=41,selected="3",trial_seen=state.time,menu=g["JOIN_CANARY"],previous_detail={"hd_status_accepts":2})
    def step():
        state.time+=500000
        return g["display_idle"](st,{},[0,"DTS"]+[0]*6+["On","0"],{"hd_status_accepts":state.count})
    check(step() and "check" not in log,"premature return")
    if kind=="alt":state.count+=1
    if kind=="no_dts":state.block=alt
    if kind=="loss":state.lines=(1,0)
    if kind=="invalid":state.count+=1;state.block=alt
    if kind=="other":state.choice=("off","off")
    if kind=="timeout":state.time+=32000000
    try:step()
    except ValueError:
        check("check" not in log and kind in ("loss","invalid","other","timeout"),"wrong rejection")
        return
    check(kind in ("alt","no_dts") and "check" not in log,"invalid recovery")
    state.block=TRIAL
    state.choice=g["DISPLAY_NORMAL"]
    state.lines=(0,1)
    check(step() and "check" not in log,"input absent")
    state.lines=(1,1)
    check(step() and log.count("check")==1 and "display" not in st,"menu return")
if __name__=="__main__":
    for mode in profiles():
        for kind in ("alt","loss","invalid","other","timeout","no_dts"):simulate(mode,kind)
        for codec in ("PCM","DTS","DTS_HD"):
            video_observer(mode,codec)
            pc_observer(codec)
            if codec!="PCM":playback(codec,mode)
    print("Checked both measured display variants, 12 decision paths and all observers.")
