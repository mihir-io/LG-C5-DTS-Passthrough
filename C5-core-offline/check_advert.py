"""Exercise guards, the emergency rollback and link faults without a TV or ADB."""
from advert_live import program,check,json,OUT
from types import SimpleNamespace
from copy import deepcopy

def rejected(f,*args):
    try:f(*args)
    except ValueError:return
    raise AssertionError("unexpected acceptance")

class Exit(Exception):pass

def replay(port,mode,fail=False):
    body,old,new=program(port,mode)
    env={}
    exec(body,env)
    state=json.loads((OUT/"hdmi1.json").read_text())
    current=old
    front=1
    calls=[]
    clock=1
    def us():return clock
    def sleep(s):
        nonlocal clock
        clock+=round(s*1e6)
    def update(action,service,data):
        nonlocal current
        check((service,action,data["id"])==("eim","updateEdid","HDMI_"+str(port)),"port")
        values=json.loads(data["values"])
        check(sorted(values)==["earc_audio","hpd_reset"] and values["hpd_reset"] is True,"call")
        current={env["BLOCKS"]["TrueHD"]:old,env["BLOCKS"]["TrueHD+dts"]:new}[values["earc_audio"]]
        calls.append(current)
        if fail and len(calls)==1:raise ValueError("lost acknowledgement")
        return {"returnValue":True}
    def control():
        x=deepcopy(state)
        x.update(x["profile"])
        x["ports"][port-1]=current
        return x
    def app(method,p):
        nonlocal front
        check(method=="launch" and p in (1,2),"input")
        front=p
        return {"ok":True}
    def leave(n):raise Exit(n)
    stub=SimpleNamespace(pipe=lambda:(3,4),fork=lambda:2,close=lambda fd:None,
        write=lambda fd,data:1,waitpid=lambda *a:(2,0),read=lambda *a:b"",_exit=leave)
    env.update(os=stub,signal=SimpleNamespace(SIGHUP=1,SIGPIPE=2,SIGINT=3,SIGTERM=4,SIG_IGN=0,signal=lambda *a:None),
        CLOCK=us,time=SimpleNamespace(sleep=sleep),system_check=lambda:None,read_state=lambda:state["row"],
        values=lambda key:{"AudioData":"1"},request_audio=update,lg_app=app,
        foreground=lambda:"com.webos.app.hdmi"+str(front),edid_digest=lambda p:current,
        snapshot_hdmi=lambda:deepcopy(state),controls=control)
    env["confirm"](state)
    for k,v in (("front","other"),("menu",{}),("absent",False),("cache",None),("services",{})):
        rejected(env["confirm"],dict(state,**{k:v}))
    bad=deepcopy(state)
    for item in bad["edid"]["data"]:item["ctrlType"]=1
    rejected(env["confirm"],bad)
    rejected(env["service_update"],2,env["BLOCKS"]["TrueHD"],True)
    rejected(env["service_update"],port,"invalid",True)
    check(not calls,"writes on rejection")
    if mode=="movie":env["movie_rounds"]=lambda r,t:None
    run=env["test_window"]()
    check(bool(run["errors"])==fail and current==old and front==1 and calls==[old if mode=="same" else new,old],"rollback")
    for reason in ("timeout","eof","complete"):
        current=new
        calls.clear()
        front=2 if env["SWITCH"] else 1
        stub.read=lambda *a:b"D" if reason=="complete" else b""
        env["select"]=SimpleNamespace(select=lambda *a:([] if reason=="timeout" else [3],[],[]))
        try:env["timer"](3,4)
        except Exit:pass
        if reason=="complete":check(not calls,"double rollback")
        else:check(calls==[old] and current==old and front==1,"independent rollback")
if __name__=="__main__":
    for p,m in ((3,"same"),(3,"hold"),(1,"switch"),(1,"movie")):
        for fail in (False,True):replay(p,m,fail)
    print("Eight trial replays including lost replies, state checks and 24 watchdog decisions passed.")
