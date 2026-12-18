"""Offline guard tests with the original optical, speaker and Bluetooth control traces."""
from dwell_probe import extended,long_monitor,reopen
from fast_probe import once,check,get
from fedora_probe import source,STOCK,TRIAL
from option_resident import PROFILES,OPT
from types import SimpleNamespace as NS
import threading,re

def bench(mode,record):
    t=get("fed-"+record)["tv"]
    s=NS(t=0,addr=OPT,levels=(1,1),changed=False,accepted=3)
    sample=NS(lock=threading.Lock(),baseline=[0,0,0,3],windows=[{}])
    g=dict(require=check,CLOCK=lambda:s.t,output_ports=lambda:s.out,OPT_DIGEST=OPT,
           values=lambda _:s.h,statnum=lambda k:s.accepted,NORMAL=("external_arc","passThrough","on","bitstream"),
           sampler=sample,sleep_note=lambda *a:None,re=re)
    exec(source("renew_guard_tv.py")+"\n"+source("dwell_clock_tv.py"),g)
    sig=next(z for z in t["signal"] if z[3]==OPT and z[7:9]==["0","0"] and z[-1]=="0" and z[4]=="None")
    ports=t.get("ports_seen") or [p for ts,p,v in t["port_state"]]
    s.out=next(p for p in ports if p[2][:3]==["0","0","1"] and p[3][0]=="Off" and
               (g["output_evidence"](p,"external_optical") if mode=="optical" else p[1][:4]==["0","0","0","1"]))
    if mode=="optical":
        check(g["pcm_event"]([l for l in t["out"] if "OPTIC" in l],t["start"],"external_optical"),"PCM callback")
    row=next(z for z in t["rows"] if z[8:10]==["Off","1"])
    s.h=dict(zip(("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate"),sig[5:]))
    proof=g["dwell_proof"]
    check(proof(mode,OPT,(1,1),row,s.out,s.h),"stock proof")
    for k in ("N","CTS","SamplingRate"):check(not proof(mode,OPT,(1,1),row,s.out,dict(s.h,**{k:"1"})),"clock")
    check(not proof(mode,TRIAL,(1,1),row,s.out,s.h) and not proof(mode,OPT,(0,1),row,s.out,s.h),"unverified output")
    gap=dict(mode=mode,count=3,start_at=0)
    def tick():
        g["dwell_clock"]({}, {},gap,("away",),OPT,(1,1),row)
    for i in range(355):
        s.t=3000000+i*500000
        tick()
    check(gap["elapsed"]==177000000 and sample.windows[0]["held"]==gap["elapsed"],"timer accounting")
    for field,value in (("accepted",4),("t",184000000)):
        old=getattr(s,field)
        setattr(s,field,value)
        try:tick()
        except ValueError:pass
        else:raise ValueError("failed to reject "+field)
        setattr(s,field,old)
    g["dwell_clock"]({}, {},gap,g["NORMAL"],STOCK,(1,1),row)
    try:tick()
    except ValueError:pass
    else:raise ValueError("repeat transition")
    print(mode,"elapsed, fresh clock rejection, cable, replay, admission and deadline checks passed")

if __name__=="__main__":
    print("session",len(extended()[0]))
    for mode,record in (("speaker","opt-spk3"),("optical","renew-core-o9"),("buds","bt-ma1")):
        bench(mode,record)
        for fmt in ("DTS","DTS_HD"):
            long_monitor(fmt,mode)
            reopen(fmt,500,180)
