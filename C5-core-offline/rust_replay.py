"""Translate measured events into the same supervisor protocol as the live adapter.
The expected outcomes stay on the laptop. No executable TV package is sent to the builder.
"""
import bisect, collections, hashlib, json, re, sys, zlib, base64
from rust_wire import rs_link
from rust_build import OUT, TARGET, remote, binary
from verify_reopen import get
from verify_arc import record

def session(mode,owner,window):
    rows=[]
    def emit(at,op,**data):
        rows.append(dict(owner=owner,at=at,op=op,**data))
    emit(window,"open",mode=mode,window=window)
    return rows,emit

def arc(tag):
    capture=record(tag)
    t=capture["tv"]
    rows,emit=session("arc",t["owner"],t["driver"]["window"])
    p=t.get("published",t["before_limits"])
    at,(_,stats)=capture["stages"]["waiting"]
    emit(at,"stats",stats=stats)
    emit(p["end"],"plan",link=rs_link(p))
    emit(t["regenerated"]["end"],"readback",link=rs_link(t["regenerated"]))
    def frames(seq):
        for f in seq:emit(f["end"],"frame",frame=f)
    def leg(d):
        frames(d.get("transition",[]))
        frames(d["frames"])
        emit(d["read_at"],"stats",stats=d["stats"])
        emit(d["read_at"],"verify",log=t["log"])
    leg(t)
    w=t.get("setting",{})
    for at,s in t.get("beats",w.get("beats",[])):emit(at,"stats",stats=s)
    if "away" in t:
        for k,port in (("away",1),("back",3)):
            emit(t[k]["request"],"change",to=port)
            leg(t[k])
    elif w:
        emit(t["read_at"]+1,"change",to=0)
        frames(w["transition"])
        emit(w["returned"]["end"],"plan",link=rs_link(w["returned"]))
        # The legacy resume message did not save the checked snapshot. Use
        # the recorded post-repair hashes, pinned to the first returned frame.
        q=rs_link(w["returned"])
        f=t["back"]["frames"][0]
        q["links"][0],q["links"][2]=f["input1"],f["edid"]
        emit(t["back"]["ready"],"readback",link=q)
        leg(t["back"])
    rows.sort(key=lambda x:x["at"])
    emit(rows[-1]["at"],"close")
    return rows

def menu_rows(emit,c):
    for prev,issued,reply,at,_,_,tried in c["resident"]["menu_timing"]:
        emit(at,"menu",since=prev,issued=issued,reply=reply,retried=tried)
    for at,stats in c["resident"]["changes"]:
        emit(at,"stats",stats=stats)

def timing(n):
    c=get("fed-auto"+str(n))["core"]
    t=get("fed-time-"+{33:"ma05",34:"ma2",35:"core05",36:"core2",37:"speaker"}[n])["tv"]
    rows,emit=session("earc",t["instance"],c["driver"]["window"])
    menu_rows(emit,c)
    rows.sort(key=lambda x:x["at"])
    emit(rows[-1]["at"],"close")
    return rows

def earc(tag,n):
    t=get("fed-time-"+tag)["tv"]
    c=get("fed-auto"+str(n))["core"]
    rows,emit=session("earc",t["instance"],t["signal"][0][0])
    times=[r[0] for r in t["rows"]]
    events=t.get("events",[])
    away=next((v[0] for v in events if v[1]=="request"),10**16)
    back=next((v[0] for v in events if v[1]=="settled"),10**16)
    args={"speaker":["tv_speaker","passThrough","on"],"optical":["external_optical","passThrough","on"]}
    normal=["external_arc","passThrough","on"]
    w=c["optical_counters"][0] if n<37 else {}
    for at,owner,acc,edid,act,plug,data,nval,cts,codec,rate in t["signal"]:
        i=bisect.bisect_left(times,at)
        r=t["rows"][min(i,len(times)-1)]
        if i and at-times[i-1]<abs(r[0]-at):r=t["rows"][i-1]
        menu=normal if not away<=at<back else args.get(tag,["external_arc","passThrough","off"])
        route=dict(front="3",menu=menu,decoder=r[3],started=r[4],mute=r[7],hardware=r[8],
            output_mute=r[9],clock=[plug,data,nval,cts],profile=edid,activation=act,
            cables=[1,1],accepts=acc,codec=codec,hz=rate)
        if abs(at-r[0])>500000:route["started"]="0"
        emit(at,"route",route=route)
        rows[-1]["owner"]=owner
    if w.get("arm"):
        sample,armed,returned,count,owner=w["arm"]
        assert owner==t["instance"]
        emit(armed,"arm",window=dict(sample=sample,armed=armed,back=returned,count=count))
        if w.get("candidate"):
            first=w["candidate"]
            proof=next(v for u,k,v in c["resident"]["edid_events"] if k=="eARC status verified" and v[0]==first)
            entry=next(d["route"] for d in rows if d["op"]=="route" and d["at"]>=first and d["route"]["accepts"]==count+1)
            # The fast sampler records its clock pair and sndout independently.
            raw=dict(entry,hardware=w["initial_ports"][3][0],clock=["1","1"]+w["clock_pair"],
                output_mute=w["initial_ports"][2][2],codec=w["clocked"][0],hz=w["clocked"][1])
            emit(first,"candidate",route=raw)
            active=dict(raw,hardware="On")
            emit(w["hardware_on"],"candidate",route=active)
            emit(proof[2],"confirm",route=active)
            emit(w["checked_output"][1],"proof",codec=w["clocked"][0],slot=0,start=returned,log=t["out"])
        else:
            emit(w["checked_output"][1],"proof",codec=w["checked_output"][2],slot=0,start=returned,log=t["out"])
    rows.sort(key=lambda x:x["at"])
    emit(rows[-1]["at"],"close")
    return rows

def repairs(n):
    """Replay the recorded stock/trial hashes, send timestamps and cable-return history.
    Where the trace stored only the profile, replay with the known-good route.
    The negative cases check the route fields separately.
    """
    c=get("fed-auto"+str(n))["core"]
    events=c["resident"]["edid_events"]
    owner=next(v[1] for at,k,v in events if k=="rejoined")
    rows,emit=session("earc",owner,c["driver"]["window"])
    start=None
    for at,k,v in events:
        if k in ("detached","option suspended"):
            count=v[-1]
        elif k in ("observed","send","rejoined"):
            if k=="observed":
                kind,profile=v
                start=start or at
            stamp=at
            optical=["0","0","0","1"]
            output=["1","1","0"]
            earc="On"
            if k=="send":
                stamp,opt,out,enhanced=v[2]
                optical=opt[:4]
                output=out[:3]
                earc=enhanced[0]
            emit(at,"repair",current=count,check=dict(kind=kind,start=start,count=count,
                profile=profile,port="3",pins=[1,1],menu=["external_arc","passThrough","on"],
                optical=optical,output=output,earc=earc,measured=stamp))
            if k=="rejoined":start=None
    emit(rows[-1]["at"],"close")
    return rows

def recordings():
    traces={}
    for name in ("core01","switch04","auto02","speaker02"):
        traces["arc-"+name]=arc("bounded-"+name)
    for n in range(33,38):traces["health-"+str(n)]=timing(n)
    for n in (17,30,37):traces["repair-"+str(n)]=repairs(n)
    for i,tag in enumerate(("ma05","ma2","core05","core2","speaker","optical","mixed")):
        traces["earc-"+tag]=earc(tag,min(33+i,37))
    return traces

def encode(rows):
    return b"".join(json.dumps(x,separators=(",",":")).encode("ascii")+b"\n" for x in rows)

def inputs(traces):
    return b"".join(map(encode,traces.values()))

def verify(traces,raw):
    replies=[json.loads(l) for l in raw.splitlines()]
    assert len(replies)==sum(map(len,traces.values())),(len(replies),"reply count")
    failed=[]
    results={}
    offset=0
    for tag,rows in traces.items():
        seq=replies[offset:offset+len(rows)]
        offset+=len(rows)
        counts=collections.Counter(d["action"] for d in seq)
        errors=[(i,r["at"],r["op"],a["reason"]) for i,(r,a) in enumerate(zip(rows,seq)) if a["action"]=="stop"]
        valid=not errors and seq[-1]["action"]=="release"
        if tag.startswith("arc-"):
            expected=["DTS"]
            if "switch" in tag:expected+=["PCM","DTS"]
            elif "core" not in tag:expected+=["DTS"]
            plans=[d["ports"] for d in seq if d["action"]=="restrict"]
            valid &= [d["codec"] for d in seq if d["action"]=="verified"]==expected
            valid &= plans==([[3,1],[3]] if "speaker" in tag or "auto" in tag else [[3,1]])
        elif tag.startswith("repair-"):
            valid &= (counts["publish"],counts["rejoin"])=={"repair-17":(0,2),"repair-30":(1,1),"repair-37":(2,2)}[tag]
        elif tag.startswith("earc-"):
            codec="hd" if "ma" in tag or "optical" in tag else "core"
            valid &= counts[codec]>=2 and seq[-2]["action"]==codec
            if tag.endswith("mixed"):valid &= min(counts["core"],counts["hd"],counts["stock"])>0
            else:valid &= counts["suspend"]>0
            if tag.endswith(("05","2")):
                valid &= counts["verified"]==1 and all(not d["renew"] for d in seq if d["action"]=="hold")
        else:valid &= counts["watch"]>0 and counts["refresh"]>0
        if not valid:
            failed.append(tag)
            print(tag,errors[:1],dict(counts),str(seq[-2])[:84])
        results[tag]=dict(frames=len(rows),actions=dict(counts),ok=valid)
    if failed:raise ValueError(failed)
    return results

def run():
    b=binary()
    traces=recordings()
    data=inputs(traces)
    run="gzip -dc | {} --replay"
    import gzip
    zipped=gzip.compress(data)
    native=remote(run.format("target/release/c5-supervisor"),zipped)
    results=verify(traces,native)
    emu=remote(run.format("qemu-arm target/"+TARGET+"/release/c5-supervisor"),zipped)
    if native!=emu:raise ValueError("ARM mismatch")
    digest=lambda data:hashlib.sha256(data).hexdigest()
    report=dict(binary=digest(b),inputs=digest(data),decisions=digest(emu),tests=results)
    (OUT/"replay.json").write_text(json.dumps(report,indent=2))
    print("native and ARM identical",len(results),len(emu.splitlines()),report["binary"])
    for k,v in results.items():print(k,v["frames"],v["actions"].get("verified",0))
if __name__=="__main__":run()
