"""Offline replay of the EIM owner combined with the saved resident program."""
from resident_port import prepared,check,LINK,TRIAL_LINK,LOG,json
from types import SimpleNamespace
from copy import deepcopy

def exercise(case):
    plan,program=prepared()
    stock=plan["before"]
    state=json.loads((LOG/(plan["snapshot"]+".json")).read_text())
    env={}
    exec(program.decode("ascii").split("\nvlc_trial(VideoSession(")[0],env)
    link=LINK
    clock=0
    calls=[]
    notices=[]
    active=False
    gated=False
    def sleep(x):
        nonlocal clock
        clock+=int(x*1000000)
    def current():
        u=deepcopy(state)
        u.update(deepcopy(env["GATED"] if gated else stock))
        u["ports"][0]=link
        if case=="service":u["services"]={}
        return u
    def release(fd,left,driver):
        nonlocal active
        check(not driver and left==54 and link==TRIAL_LINK,"EDID lease")
        active=True
        sleep(3)
        active=False
        return b"" if case=="lost" else b"R"
    def send(action,svc,req):
        nonlocal link,gated
        if action=="setConfigs":
            check(svc=="config" and not active and req=={"configs":{"tv.model.edidType":env["ORIGINAL"] if gated else env["TRIAL"]}},"policy")
            gated=not gated
            return
        check(not active and (action,svc,req["id"])==("updateEdid","eim","HDMI_1"),"EDID scope")
        msg=json.loads(req["values"])
        check(msg["hpd_reset"] is True and len(msg)==2,"narrow update")
        link={env["BLOCKS"]["TrueHD"]:LINK,env["BLOCKS"]["TrueHD+dts"]:TRIAL_LINK}[msg["earc_audio"]]
        calls.append(link)
        if case=="lost_reply" and len(calls)==1:raise ValueError("reply")
    def record(fd,x):
        check(len(json.dumps(x))<3900,"message size")
        notices.append(x)
    env.update(controls=current,send_result=record,request_audio=send,repeat_release=release,
               raw=lambda p:b"link_hpd:1\nlink_video_width:3840",edid_digest=lambda n:link,
               CLOCK=lambda:clock,audio_absent=lambda:not active,time=SimpleNamespace(sleep=sleep),
               os=SimpleNamespace(_exit=lambda code:None))
    if "GATED" in env:
        env.update(model_prepare=lambda:None,model_alarm=lambda *a:(8,9),
            model_snapshot=lambda:dict(profile=env["TRIAL"],db=env["CHANGED_DB"],connected=stock["connected"],
            services=state["services"],cache=state["cache"]),
            profile=lambda:env["TRIAL"] if gated else env["ORIGINAL"],
            db_digest=lambda:env["CHANGED_DB"] if gated else stock["db"])
        env["os"].close=lambda fd:None
        env["os"].write=lambda fd,data:1
        env["os"].waitpid=lambda a,b:(a,0)
    env["profile_owner"](stock,1,2,True)
    check(not gated and link==LINK and calls==([] if case=="service" else [TRIAL_LINK,LINK]),"unexpected write")
    if case!="service":check(notices[-1]["profile_end"]["restored"],"cleanup")

def check_menu():
    import resident_menu_tv as watch
    from threading import Event
    barrier=Event()
    clock=[1000000]
    watch.CLOCK=lambda:clock[0]
    watch.json=json
    watch.require=check
    watch.selected_port=lambda:"1"
    steady={"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"}
    watch.sound_items=lambda:steady
    watch.sound_call=lambda k,v:{"returnValue":True,"settings":watch.sound_items()}
    row=[None]*8+["On","0"]
    data,st={},{}
    watch.menu_sample(st,data,row,True)
    calls=[]
    def busy():
        calls.append(1)
        barrier.wait(1)
        if len(calls)==1:raise json.JSONDecodeError("blank","",0)
        return steady
    def reject(sample):
        try:watch.menu_sample(st,data,sample,False)
        except ValueError:return
        raise AssertionError("guard should have tripped")
    watch.sound_items=busy
    clock[0]+=1250000
    watch.menu_sample(st,data,row,True)
    for _ in range(10):
        clock[0]+=150000
        watch.menu_sample(st,data,row,False)
    reject(row[:9]+["1"])
    reject(row[:8]+["Off","0"])
    barrier.set()
    st["query"][0].join(2)
    watch.menu_sample(st,data,row,False)
    check(len(calls)==2 and data["settings"][-1][-1],"bounded retry")
    clock[0]+=4000000
    reject(row)
    st.update(issued=clock[0]-900000,query=(SimpleNamespace(is_alive=lambda:True),dict(retried=True)))
    watch.menu_sample(st,data,row,False)
    clock[0]+=1000000
    reject(row)
    try:watch.menu_store(st,data,dict(value=(clock[0],["external_optical","auto","on"],"1")),clock[0])
    except ValueError:return
    raise AssertionError("optical")

if __name__=="__main__":
    for case in ("normal","lost","lost_reply","service"):exercise(case)
    check_menu()
    print("Normal return, controller loss, missing replies, menu stalls, mute, eARC and service mismatch passed.")
