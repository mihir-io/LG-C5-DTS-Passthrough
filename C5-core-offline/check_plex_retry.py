"""Offline regression for the C5/Onn Optical attempt and unsafe counterexamples."""
from plex_retry import prepared,check,OPT,AUTO,OUT,LINK
from fedora_probe import get
from copy import deepcopy
from check_renew import reject
import json

def test(tag="41"):
    ref=get("eim-"+tag+"-plex-optical-01")["natural"]
    initial=json.loads((OUT/("dts-eim-"+tag+".json")).read_text())["core"]
    raw=initial["optical_counters"][0]
    raw["prior"]=max(a[0] for a in initial["samples"] if a[0]<raw["start"] and a[8:10]==["On","0"])
    assert initial["errors"][0]==("encoded audio with eARC off" if tag=="41" else "ValueError retry without confirmed PCM")
    assert [a[2][1] for a in initial["resident"]["edid_events"] if a[1]=="armed"]==([AUTO,OPT] if tag=="41" else [OPT])
    if tag=="44":
        # No independent Optical snapshot follows the fifth start before
        # handover. Only replay the fourth, which does have a paired reading.
        raw=deepcopy(raw)
        raw["changes"]=raw["changes"][:-1]
        raw["retry_evidence"]=[]
    _,b=prepared()
    g={}
    exec(b.decode().split("\nAUDIT_START=CLOCK()")[0],g)
    assert g["resident_poll"]({"phase":None,"selected":None},123456)==.78
    assert g["resident_poll"]({"phase":["DTS-HD"],"selected":"1"},123456)==.12
    t,v=raw["changes"][-1]
    base=raw["changes"][0][1]
    out=deepcopy(next(q for q in ref["ports_seen"] if q[0]>=t))
    sample=next(q for q in ref["signal"] if q[0]>=t)
    row=next(q for q in ref["rows"] if q[0]>=t)
    clock=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),sample[5:]))
    lines=[s for s in ref["out"] if float(s.split("]")[0][1:])*1e6<t]
    assert out[0]-t<170000 and sample[3]==OPT
    def attempt(counts=v,ports=out,profile=OPT,accept=base[3],n="23296",event=lines,window=raw):
        g.update(output_ports=lambda:ports,edid_digest=lambda p:profile,read_state=lambda:row,
                 values=lambda k:dict(clock,N=n),audio_events=lambda:event,statnum=lambda k:accept)
        return g["retry_evidence"](deepcopy(window),t,counts,base)
    check(attempt()==1,"isolated fourth attempt")
    check(attempt(event=ref["out"])==1,"unrelated later ARC events changed the sampled output")
    # The same later event must cause rejection when it is the only PCM
    # evidence or when the physical output changed during our two reads.
    reject(lambda:attempt(event=[s for s in ref["out"] if ": ARC pcm " in s]))
    handover=deepcopy(out)
    handover[1][3]="1"
    handover[2][2]="0"
    reads=iter((out,handover))
    g["output_ports"]=lambda:next(reads)
    reject(lambda:g["retry_evidence"](deepcopy(raw),t,v,base))
    for i in range(4):
        c=list(v)
        c[i]+=1
        reject(lambda:attempt(counts=c))
    for i,j,val in ((1,4,"Pass-Through"),(1,3,"1"),(2,2,"0"),(2,0,"1"),(3,0,"On")):
        ports=deepcopy(out)
        ports[i][j]=val
        reject(lambda:attempt(ports=ports))
    for kw in (dict(profile=LINK),dict(n="0"),dict(accept=v[3]+1),dict(event=[]),
               dict(event=lines+["[%.6f] hd status codec=7 accepted"%(t/1e6)]),
               dict(window=dict(raw,prior=raw["start"]-1800000))):
        reject(lambda:attempt(**kw))
    burst=deepcopy(raw)
    burst["changes"][-2][0]=t-80000
    reject(lambda:attempt(window=burst))
    check(attempt()==1,"isolated repeat")
    # Verify the complete independent PCM proof used by the slower monitor.
    at=out[0]+10000
    menu=["external_optical","passThrough","on"]
    d=dict(last_arc=raw["prior"],opt_at=raw["start"],opt_read=at,verified_opt=True,
           opt_count=base[3],menu=menu,selected="1",previous_detail={"hd_status_accepts":base[3]})
    r=list(row)
    r[1:3]=["DTS","768000"]
    g.update(CLOCK=lambda:at,menu_result=lambda:(at-20000,menu,"1"))
    x=g["checked_route"](d,{},r,False)
    assert g["resident_classify"](d,x,menu,"1",at)[0]=="optical"
    for change in (dict(proof=None),dict(verified_opt=False),dict(opt_at=at-17000000)):
        reject(lambda:g["resident_classify"](dict(d,**change),x,menu,"1",at))
    for name,rate in (("DTS_HD","192000"),("DTS","48000"),("DTS","0")):
        reject(lambda:g["resident_classify"](d,[x[0],name,rate]+x[3:],menu,"1",at))
    print("Optical input-only proof reproduced. Refused new routing, acceptance, mute, rate, clock, timing, output and EDID conflicts.")
if __name__=="__main__":
    for tag in ("41","42","44"):test(tag)
