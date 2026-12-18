"""Reproduce the two recorded races and check the fail-closed boundaries offline."""
from timing_owner import repaired,check
from fedora_probe import get,TRIAL
from types import SimpleNamespace as NS
from copy import deepcopy
import threading
import re

def requires_stop(fn):
    try:fn()
    except ValueError:return
    raise ValueError("accepted invalid route")

def clock_test(s,n,name):
    c=get("fed-auto"+str(n))["core"]
    t=get("fed-fast-"+name)["tv"]
    old=c["optical_counters"][-1]
    first,v=old["changes"][-1]
    base=old["changes"][0][1]
    on=next(row[0] for row in c["samples"] if row[0]>first and row[8]=="On")
    back=next(u for u,k,x in t["events"] if k=="return_reply")
    out=deepcopy(t["port_state"][-1][1])
    z=t["signal"][-1]
    h=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),z[5:]))
    arg=NS(p=(1,1),edid=TRIAL,id=t["instance"])
    g=dict(FED_TRIAL=TRIAL,values=lambda k:h,cable_levels=lambda:arg.p,edid_digest=lambda _:arg.edid,
           output_ports=lambda:out,MODULE=None,os=NS(stat=lambda _:NS(st_ino=arg.id)))
    exec(s[s.index("def valid_hdmi_clock("):s.index("class OpticalSampler:")],g)
    test=g["admit_candidate"]
    armed={"arm":[first-480000,first-360000,back,base[3],arg.id]}
    check(g["arc_path"](out) and out[3][0]=="Off" and on-first<800000,"unexpected capture")
    check(not test({},v,base,first) and test({},base,base,first),"unarmed")
    for k in ("HDMIConnected","N","CTS","AudioData","Codec","SamplingRate"):
        val=h[k];h[k]="0"
        check(not test(deepcopy(armed),v,base,first),"clock "+k)
        h[k]=val
    for k,x in (("p",(0,1)),("p",(1,0)),("edid","bad"),("id",0)):
        val=getattr(arg,k);setattr(arg,k,x)
        check(not test(deepcopy(armed),v,base,first),"route "+k)
        setattr(arg,k,val)
    for i,j,val in ((1,0,"1"),(1,3,"0"),(2,0,"0"),(2,1,"0"),(2,2,"1"),(3,0,"unknown")):
        old=out[i][j];out[i][j]=val
        check(not test(deepcopy(armed),v,base,first),"port")
        out[i][j]=old
    check(not test(deepcopy(armed),v,base,first+1800000),"expired arm")
    check(test(armed,v,base,first) and "hardware_on" not in armed,"candidate")
    check(not test(armed,v,base,first+800000) and not test(armed,v[:3]+[v[3]+1],base,first+50000),"deadline/count")
    out[3][0]="On";out[0]=on
    check(test(armed,v,base,on) and armed["hardware_on"]==on,"observed activation")
    out[3][0]="Off"
    check(not test(armed,v,base,on+10000),"output dropped again")
    print(name,"sample gap ms",(on-first)/1000,"replay and rejection checks passed")

def menu_test(s,n,record):
    a=get("fed-auto"+str(n))["core"]
    t=get("fed-"+record)["tv"]["switch"]
    reads=a["resident"]["settings"]
    prev=max(u for u,v,*_ in reads if u<t)
    at,done,port,mode,retry=next(row for row in reads if row[0]>t)
    check(done-prev>5000000 and retry and port=="3","capture")
    g=dict(require=check,JOIN_CANARY=["external_arc","passThrough","on"])
    exec(s[s.index("def menu_store("):s.index("def selected_port(")],g)
    st=dict(menu_at=prev,selected="1",menu=g["JOIN_CANARY"],previous_start="1")
    delay=g["resident_poll"](st,prev+185000)
    check(.46<delay<.47,"late dispatch")
    # Even if the 3.3s wait happens after dispatch, the previous menu
    # will remain inside the original retry deadline. Expired data still fails.
    issued=prev+700000
    r=dict(value=(issued+at-t,g["JOIN_CANARY"],port),retried=True,since=prev,issued=issued)
    r["from"]="1"
    g["menu_store"](st,{},r,issued+done-t)
    check(st["selected"]=="3","port")
    requires_stop(lambda:g["menu_store"](st,{},r,issued+4000000))
    requires_stop(lambda:g["menu_store"](st,{},dict(r,value=(issued,["external_arc","passThrough","off"],"3")),issued+1))
    print(n,"old age",(done-prev)/1e6,"retry, expiry and changed output checks passed")

def returned_stream(s,n,tag):
    record=get("fed-auto"+str(n))
    c=record["core"]
    t=get("fed-time-"+tag)["tv"]
    baseline=c["optical_counters"][-1]
    count=baseline["arm"][3]
    seen=[v for u,k,v in c["resident"]["edid_events"] if k=="eARC status verified"][0]
    stamp=seen[2]
    first=baseline["candidate"]
    state=NS(now=stamp,edid=TRIAL,port="3",powers=(1,1),menu=("external_arc","passThrough","on","bitstream"),
             accepted=count+1,route="eARC",lines=c["log"])
    opt={"mode":"earc","count":count,"reduced":"seen","earc_off":True,"return_at":baseline["arm"][2],
         "timing_window":deepcopy(baseline)}
    out=deepcopy(next(ports for u,ports,_ in t["port_state"] if u>stamp and ports[3][0]=="On" and ports[2][3]=="Pass-Through"))
    h=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),t["signal"][-1][5:]))
    guard=NS(lock=threading.Lock(),problem=None,baseline=None)
    g=dict(require=check,values=lambda _:h,FED_TRIAL=TRIAL,NORMAL=state.menu,HDMI_THREE="3",
           read_option=lambda:state.menu,foreground=lambda:state.port,cable_levels=lambda:state.powers,
           statnum=lambda k:state.accepted,edid_digest=lambda p:state.edid,luna_audio=lambda k:dict(arcActivation=state.route),
           read_state=lambda:t["final"],output_ports=lambda:out,CLOCK=lambda:state.now,OPTION_EDID={"earc":["seen"]},
           sampler=guard,sleep_note=lambda *a:None,audio_events=lambda:state.lines,re=re)
    exec(s[s.index("def valid_hdmi_clock("):s.index("class OpticalSampler:")],g)
    confirm=lambda: g["confirm_earc"]({}, {},deepcopy(opt))
    check(confirm(),"valid proof")
    for k,bad in (("powers",(0,1)),("accepted",count+2),("accepted",count),("route","ARC"),("menu",("other",)),
                  ("port","1"),("edid","old"),("now",first+1500000)):
        prior=getattr(state,k);setattr(state,k,bad)
        requires_stop(confirm)
        setattr(state,k,prior)
    for k,bad in (("earc_off",False),("reduced","other"),("sent",1),("pulse",first),("mode","optical")):
        requires_stop(lambda:g["confirm_earc"]({}, {},dict(opt,**{k:bad})))
    pending=deepcopy(opt)
    pending["timing_window"].pop("hardware_on")
    guard.baseline=[1]
    guard.sample=lambda:None
    state.now=first+300000
    check(not g["confirm_earc"]({}, {},pending) and "confirmed" not in pending,"accepted before hardware")
    state.now=first+810000
    requires_stop(lambda:g["confirm_earc"]({}, {},pending))
    guard.baseline=None
    state.now=stamp
    check(g["confirm_earc"]({}, {},opt),"valid handover")
    stream=lambda:g["confirm_earc_stream"](opt,t["final"],h)
    state.lines=[l for l in c["log"] if not l.startswith("[") or float(l[1:l.index("]")])*1000000 < stamp+800000]
    stream()
    good=state.lines
    for text in ("ARC ???","eARC Output Format : 1,"):
        state.lines=[l for l in good if text not in l]
        requires_stop(stream)
    state.lines=good
    out[3][0]="Off"
    requires_stop(stream)
    print(tag,"live recording, missing evidence, changed route, second admission and timeout checks passed")

if __name__=="__main__":
    b=repaired()[0].decode()
    for n,name in [(24,"earcma"),(25,"earcma2")]:clock_test(b,n,name)
    for n,name in [(26,"hold-optical1"),(27,"mixed1")]:menu_test(b,n,name)
    for n,name in [(33,"ma05"),(34,"ma2"),(35,"core05")]:returned_stream(b,n,name)
