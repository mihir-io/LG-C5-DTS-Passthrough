"""Offline regression for the two recorded DTS labels and a one-shot port recovery."""
from renew_resident import prepare,get,AUTO,OPT
from renew_source import automatic_player
from renew_probe import passive
from fedora_probe import TRIAL, STOCK, check, profile
from types import SimpleNamespace
from copy import deepcopy

def reject(fn):
    try:fn()
    except (ValueError,KeyError):return
    raise ValueError("expected refusal")

class Immediate:
    def __init__(self,target,args,**kw):self.fn,self.args=target,args
    def start(self):self.fn(*self.args)
    def join(self):pass
    def is_alive(self):return False

def reconcile(g,ref,mode,case):
    active=["external_arc","passThrough","on"]
    away=["external_optical","passThrough","on"] if mode=="optical" else ["external_arc","auto","on"]
    other=OPT if mode=="optical" else AUTO
    row=get("fed-core-auto2")["tv"]["final"]
    st=dict(selected="3",identity=321,menu=active)
    data={}
    calls=[]
    snap=deepcopy(get("fed-core1")["tv"]["before"])
    snap["front"]="com.webos.app.hdmi3"
    snap["ports"][2]=STOCK
    if case=="bad controls":snap["services"]={}
    if case=="other port":snap["ports"][0]=STOCK
    def update(*values):
        calls.append(values)
        if case=="lost":raise ValueError("no acknowledgement")
    def tick(i,block,menu):
        at=100000000+i*100000
        st.update(menu=menu,menu_at=at)
        g.update(edid_digest=lambda p:block,CLOCK=lambda:at)
        g["observe_return"](st,data,row)
    g.update(threading=SimpleNamespace(Thread=Immediate),os=SimpleNamespace(stat=lambda p:SimpleNamespace(st_ino=321)),
        read_state=lambda:row,controls=lambda:deepcopy(snap),service_update=update,
        receiver=lambda:snap["connected"] if case!="receiver" else [],
        menu_result=lambda:(g["CLOCK"](),active,"1" if case=="moved" else "3"),
        output_ports=lambda:[0,["0","0","0","1"],["1","1","0"],["On"]],notify=lambda *args:None)
    tick(0,TRIAL,active)
    if case!="idle":
        if mode=="optical":st["verified_opt"]=True
        tick(10,other,away)
    if case=="cancel":st["selected"]="1"
    if case=="foreign":tick(11,"other",away)
    for i in range(12,35):
        try:tick(i,TRIAL if case=="restored" else STOCK,active)
        except ValueError:
            if case not in ("receiver","moved","bad controls","other port","lost"):raise
            if case!="lost":break
    if case=="normal":
        tick(36,TRIAL,active)
        for i in range(37,69):tick(i,STOCK,active)
        check([e[1] for e in data["edid_events"]]==["armed","settling","send","ack","verified"],"sequence")
    expected=[(3,g["BLOCKS"][g["TRIAL"]],True)] if case in ("normal","lost") else []
    check(calls==expected,mode+" "+case)

def guard(g):
    pcm=get("fed-renew-pcm1")["tv"]
    begin=pcm["events"][0][0]
    for p,tag in enumerate(("core-opt2","core-opt3")):
        t=get("fed-"+tag)["tv"]
        z=t["events"][0][0]
        for mode in ("external_optical","external_arc"):
            offset=3000000 if mode=="external_optical" else 8100000
            sample=next(s for s in pcm["ports_seen"] if s[0]>begin+offset)
            s=next(s for s in t["signal"] if s[9]=="DTS" and s[4]=="None")
            row=next(r for r in t["rows"] if r[1]=="DTS" and r[8]=="Off")
            row[9]="1" if mode=="external_optical" else "0"
            hdmi=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),s[5:]))
            menu=[mode,"passThrough","on"]
            now=z+offset+230000
            trace=get("fed-run"+str(p+1))["core"]["log"] if mode=="external_arc" and p else t["out"]
            log=[line for line in trace if float(line.split("]")[0][1:])*1e6<=now]
            sample=deepcopy(sample)
            sample[0]=now
            st=dict(menu=menu,selected="3",verified_opt=True,saw_optical=mode=="external_arc",
                    opt_at=z+300000,last_arc=z-200000,
                    previous_detail=dict(hd_status_accepts=s[2]),opt_count=s[2])
            g.update(trip_route=lambda st,data,r,changed:r,CLOCK=lambda:now,menu_result=lambda:(now,menu,"3"),
                output_ports=lambda:sample,audio_events=lambda:log,statnum=lambda key:s[2],
                edid_digest=lambda port:OPT if mode=="external_optical" else STOCK,values=lambda name:hdmi)
            def run():
                state=deepcopy(st)
                r=g["checked_route"](state,{},row,True)
                g["resident_classify"](state,r,menu,"3",now)
            try:run()
            except Exception as e:
                raise ValueError((mode,tag,sample,g["pcm_event"](log,z-200000,mode),now,log[-2:])) from e
            for ix,jx in ((1,4),(1,3),(2,2),(3,0)):
                old=sample[ix][jx]
                sample[ix][jx]="changed"
                reject(run)
                sample[ix][jx]=old
            st["opt_count"]+=1
            reject(run)
            st["opt_count"]-=1
            old=log[:]
            log.clear()
            reject(run)
            log.extend(old)
            log.append("[ %d.000000] _cb_output_status : OPTIC dts 2 ch 2 acmod 48000 Hz."%(now//1000000))
            reject(run)

def split_read(g):
    first=get("fed-renew-core-o1")["tv"]
    z=first["events"][0][0]
    snap=next(x for x in first["ports_seen"] if x[0]>z+5400000)
    now=snap[0]
    row=next(x for x in first["rows"] if x[0]>=now)
    prior=next(x for x in first["rows"] if x[0]>z+3200000)
    state=dict(menu=["external_optical","passThrough","on"],selected="3",verified_opt=True,
               saw_optical=True,opt_at=z+300000,last_arc=z-200000,
               previous_detail=dict(hd_status_accepts=1),opt_count=1)
    g.update(output_ports=lambda:snap,read_state=lambda:row,active_row=lambda x:x,statnum=lambda k:1,
             CLOCK=lambda:now,menu_result=lambda:(now,["external_arc","passThrough","on"],"3"),
             audio_events=lambda:first["out"],edid_digest=lambda p:STOCK)
    data={}
    new=g["checked_route"](state,data,prior,False)
    check(new==row and len(data["resampled"])==1 and state["menu"][0]=="external_arc","split sample")
    print("Recorded split read resolved by verified ARC PCM")

def early_ack(g):
    second=get("fed-renew-core-o2")["tv"]
    z=second["events"][0][0]
    early=next(x for x in second["ports_seen"] if x[0]>z+5100000 and
               x[2][3]=="Pass-Through" and x[3][0]=="Off")
    settled=next(x for x in second["ports_seen"] if x[0]>early[0])
    row=next(x for x in second["rows"] if x[0]>=early[0])
    after=next(x for x in second["rows"] if x[0]>=settled[0])
    count=[0]
    def output():
        count[0]+=1
        return early if count[0]<3 else settled
    def now():return (early if count[0]<3 else settled)[0]
    state=dict(menu=["external_arc","passThrough","on"],selected="3",verified_opt=True,
               saw_optical=True,opt_at=z+300000,last_arc=z-200000,
               previous_detail=dict(hd_status_accepts=3),opt_count=3)
    g.update(output_ports=output,read_state=lambda:after,active_row=lambda x:x,statnum=lambda k:3,
             CLOCK=now,menu_result=lambda:(now(),["external_arc","passThrough","on"],"3"),
             audio_events=lambda:[s for s in second["out"] if float(s.split("]")[0][1:])*1e6<=now()],
             edid_digest=lambda p:STOCK)
    data={}
    new=g["checked_route"](state,data,row,False)
    check(new==after and len(data["resampled"])==1,"ack before PCM")
    print("Recorded menu acknowledgement ahead of output verified")
    late=get("fed-renew-core-o5")["tv"]
    z=late["events"][0][0]
    early=next(x for x in late["ports_seen"] if x[0]>z+5100000 and
               x[2][3]=="Pass-Through" and x[3][0]=="Off")
    settled=next(x for x in late["ports_seen"] if x[0]>early[0])
    after=next(x for x in late["rows"] if x[0]>=settled[0])
    state.update(last_arc=z-200000,opt_at=z+300000)
    g["audio_events"]=lambda:late["out"]
    g["menu_result"]=lambda:(_ for _ in ()).throw(ValueError("duplicate menu call"))
    g["read_return"](state,{},(early[0],state["menu"],"3"))
    reject(lambda:g["read_return"](state,{},(early[0]-700000,state["menu"],"3")))
    print("Single fresh return confirmation accepted and expired sample rejected")

def join_test(g):
    c=get("fed-auto7")["core"]
    at,mode,row,out,stamp,again=c["resident"]["conflict"][0]
    data=get("fed-renew-core-o7")["tv"]
    start=data["events"][0][0]
    on=next(s for s in get("fed-renew-core-a1")["tv"]["ports_seen"] if s[3]==["On","1","0"] and
            s[2][3]=="Pass-Through")
    on[0]=out[0]+850000
    menu=["external_arc","passThrough","on"]
    def join(opt=False,expired=False,change=False,bad=False):
        samples=[deepcopy(a) for a in (out,again,on,on)]
        if opt:samples[1][1][1]="1"
        if expired:samples[2][0]+=3000000
        seq=iter(samples)
        state=dict(saw_optical=True,verified_opt=True,opt_at=start+300000,opt_read=at,
                   opt_count=1,last_arc=start-300000,menu=menu,selected="3")
        def port_sample():
            s=next(seq)
            g["observed_link"]=s[3][0]
            return s
        def ready_sink():
            check(g["observed_link"]=="On","receiver requested too soon")
            return [] if bad else g["GATED"]["connected"]
        g.update(output_ports=port_sample,statnum=lambda k:2 if change else 1,CLOCK=lambda:at,
             menu_result=lambda:(at,menu,"3"),receiver=ready_sink,
             edid_digest=lambda p:STOCK,audio_events=lambda:data["out"],
             read_state=lambda:row[:8]+["On","0"]+row[10:],active_row=lambda x:x)
        return g["joined_arc"](state,{},stamp)
    check(join()[8:10]==["On","0"],"delayed eARC")
    for k in ("opt","expired","change","bad"):
        reject(lambda:join(**{k:True}))
    print("Delayed eARC interlock, timeout, disconnected receiver and early acceptance checked")

def counters(b):
    g={}
    exec(b.decode().split("\nAUDIT_START=CLOCK()")[0],g)
    g["statnum"]=lambda k:c[k]
    g["read_counters"]=lambda:dict(c)
    ticks=iter(range(1000000,2000000,26000))
    g["CLOCK"]=lambda:next(ticks)
    r=get("fed-auto3")["core"]
    c=dict(r["driver"]["initial"])
    g["check_active"](True)
    monitor=g["OpticalSampler"]({})
    off=[0]*8+["Off","1"]
    monitor.read(off)
    for delta in (3,4,5):
        c["calls_matched"]+=delta
        monitor.read(off)
    c["calls_matched"]+=1
    reject(lambda:monitor.read(off))
    c["calls_matched"]+=6
    reject(lambda:monitor.read(off))
    c["calls_matched"]=13
    c["hd_status_accepts"]=1
    reject(lambda:monitor.read(off))
    check("rejected" in monitor.windows[0],"existing burst limit bypassed")
    print("Original burst limits, aggregate budget and no new DTS acceptance while off checked")

def test():
    b,ref=prepare()
    for c in ("DTS","DTS_HD"):
        automatic_player(c)
        for mode in ("auto","optical","listen"):passive(c,mode)
    g={}
    exec(b.decode().split("\nAUDIT_START=CLOCK()")[0],g)
    g["AUDIT_START"]=10000000
    parse=g["session_lines"]
    current=b"[ 10.000001] earc_route: active\n"
    need=b"[ 9.000001] unrelated\n"+current
    check(parse(need)==parse(b"[ 1.000001] earc_route: older\n"+need)==["active"],"old log rollover")
    reject(lambda:parse(current))
    reject(lambda:parse(need+b"earc_route: missing timestamp\n"))
    print("Prior log expiry tolerated, loss of current history or missing timestamp rejected")
    for mode in ("auto","optical"):
        for case in ("normal","lost","idle","foreign","cancel","restored","bad controls","other port","receiver","moved"):
            reconcile(g,ref,mode,case)
    print("Two menu paths, single update, no repeated pulses, inactive input, stale link and service failures OK")
    guard(g)
    split_read(g)
    early_ack(g)
    join_test(g)
    counters(b)
    print("Optical and ARC return with the recorded DTS inputs and stock output fields passed. Unsafe outputs rejected.")
if __name__=="__main__":test()
