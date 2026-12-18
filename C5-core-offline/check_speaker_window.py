"""Replay the stopped TV Speaker cycle and reject mismatched or active sources."""
from option_resident import phased, check, get, source, STOCK, OPT
from types import SimpleNamespace as S
import threading

def test():
    control=get("fed-auto18")["core"]
    w=control["optical_counters"][-1]
    initial=w["changes"][0][1]
    now,end=w["changes"][-1]
    check(end[1]-initial[1]==13 and end[3]==initial[3],"original budget")
    t=get("fed-opt-spk2")["tv"]
    row=t["rows"][-1]
    info=t["signal"][-1]
    h=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),info[5:]))
    snap=S(at=now,ports=t["port_state"][-1][1],block=STOCK)
    sampler=S(lock=threading.Lock(),windows=[w],baseline=initial,
              sample=lambda:dict(hd_status_accepts=initial[3],calls_matched=initial[1]+6))
    g=dict(CLOCK=lambda:snap.at,values=lambda k:h,output_ports=lambda:snap.ports,require=check,
           sampler=sampler,FED_ORIG=STOCK,NORMAL=("external_arc","passThrough","on","bitstream"),
           OPTION_EDID={"speaker":[OPT]},edid_digest=lambda p:snap.block)
    exec(source("speaker_window_tv.py"),g)
    ok=lambda v=end:g["speaker_budget"](w,initial,v,now)
    check(not ok(),"unconfirmed return")
    gap=dict(mode="speaker",count=initial[3])
    for ts,ports,digests in t["port_state"]:
        if ts<w["start"]:continue
        snap.at,snap.ports=ts,ports
        current=("tv_speaker","passThrough","on","bitstream") if digests[2]==OPT else g["NORMAL"]
        r=next(x for x in reversed(t["rows"]) if x[0]<=ts)
        g["mark_speaker_phase"](gap,current,digests[2],r,(1,1))
    check(gap.get("split") and ok(),"two validated phases")
    for i,n in enumerate((2,2,0,1)):
        if n:
            invalid=end.copy()
            invalid[i]+=n
            check(not ok(invalid),"excess activity")
    for key in ("CTS","N","SamplingRate"):
        h[key]="1"
        check(not ok(),"live clock")
        h[key]="0"
    snap.block=OPT
    check(not ok(),"wrong profile")
    print("Speaker replay, bounded activity, absent clocks, stock profile and no new acceptances passed.")
    print("Supervisor",len(phased()[0]))
if __name__=="__main__":test()
