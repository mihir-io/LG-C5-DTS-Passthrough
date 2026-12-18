"""Run the HDMI 3 ownership and settings cases with in-memory service replies."""
from fedora_resident import *
from types import SimpleNamespace
from copy import deepcopy
def offline():
    msg,ref=build_fed()
    env=dict(check=check,json=json,LOG=OUT,SimpleNamespace=SimpleNamespace,deepcopy=deepcopy,
             LINK=STOCK,TRIAL_LINK=TRIAL,prepared=lambda:(dict(snapshot="fed-pre",before=ref["profile"]),msg))
    exercise=source("check_resident_port.py").split("def check_menu")[0]
    exercise=exercise[exercise.index("def exercise("):].replace('"HDMI_1"','"HDMI_3"').replace('u["ports"][0]','u["ports"][2]')
    exec(exercise,env)
    for case in ("normal","lost","lost_reply","service"):env["exercise"](case)
    for c in ("DTS","DTS_HD"):
        program(c)
        for mode in ("listen","auto","optical"):build(c,mode)
        for mode in ("auto","optical"):build(c,mode,True)
    q=build("DTS","optical",True,True)
    check(b"PCM_GAP=True" in build("DTS","optical",True,"pcm") and
          pcm_gap().replace(TRIAL.encode(),STOCK.encode())==program("PCM"),"silent control")
    check(q.count(b"    close_before_change(r)")==1 and
          q.index(b"    close_before_change(r)")<q.index(b"try:trip_owner("),"pause order")
    print("Predicted HDMI 3 bytes, carriers, stock return, controller loss, missing reply and wrong services OK")
    for mode in ("auto","optical"):
        for failure in (False,True):
            v={}
            exec(source("setting_trip_tv.py").split("def sound_trip(")[0],v)
            original=ref["menu"]
            menu=dict(original)
            result=[]
            sends=[]
            def update(method,payload):
                check(method=="setSystemSettings","scope")
                k,x=next(iter(payload["settings"].items()))
                if k=="soundOutput":menu["prevSoundOutput"]=menu[k]
                menu[k]=x
                sends.append((k,x))
                if failure and len(sends)==1:raise ValueError("missing acknowledgement")
                return dict(returnValue=True)
            v.update(os=SimpleNamespace(write=lambda fd,b:result.append(json.loads(b)),close=lambda fd:None),
                json=json,time=SimpleNamespace(sleep=lambda t:None),NOW=lambda:0,sound_luna=update,
                sound_items=lambda:dict(menu))
            v["trip_owner"](1,mode,original,5)
            check(menu==original and bool(result[0][1])==failure and len(sends)==(2 if mode=="auto" else 3),"menu rollback")
    print("Both menu paths and missing acknowledgement restored")
    g={}
    exec(msg.decode().split("\nvlc_trial(VideoSession(")[0],g)
    trace=get("fed-core-opt2")["tv"]
    gap=next(s for s in trace["signal"] if s[4]=="None" and s[9:]==["DTS","0"])
    st=dict(verified_opt=True,opt_at=gap[0]-3150000,opt_count=gap[2])
    row=next(r for r in trace["rows"] if r[1:3]==["DTS","0"] and r[8:10]==["Off","1"])
    h=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),gap[5:]))
    g.update(values=lambda k:h,statnum=lambda k:gap[2],edid_digest=lambda k:gap[3])
    classify=g["resident_classify"]
    for out in ("external_optical","external_arc"):
        st["saw_optical"]=out=="external_arc"
        args=([out,"passThrough","on"],"3",gap[0])
        check(classify(dict(st),row,*args)[0] in ("optical","restoring ARC"),"unclocked metadata")
        for key in ("N","CTS","SamplingRate","opt_count","mute","other","time"):
            y,z=row.copy(),dict(st)
            if key in h:h[key]="1"
            if key=="opt_count":z[key]-=1
            if key=="mute" and out=="external_arc":continue
            if key=="mute":y[9]="0"
            if key=="other":y[1]="DTS_HD"
            if key=="time":z["opt_at"]-=20000000
            try:classify(z,y,*args)
            except ValueError:pass
            else:raise ValueError("wrong allowance "+key)
            if key in h:h[key]="0"
    print("Replayed the silent 0-Hz core label. Live clock, new acceptance, wrong mute, wrong codec and expired window all rejected.")
if __name__=="__main__":offline()
