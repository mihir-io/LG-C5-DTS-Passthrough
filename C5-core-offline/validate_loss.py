"""Offline loss trials against the ARM64 watchdog and C5 audio code."""
from collections import Counter
from hashlib import sha256
import json
from loss_lab import (LossLab,simulate,check,HERE,ASK,ANSWER,READ,CHECK,DROP,TAKE,FINAL,BIND,
                      STOPPING,FENCED,WATCHING,QUIET,UNKNOWN,FREE,RUN_OK,PROVEN,DEC)

def clocks(w):
    origin=8589943592000
    def begin():
        w.begin(origin,1,0x701,37,1)
    def e(t,*args,**kw):
        if "since" in kw:kw["since"]+=origin
        return w.send(origin+t,*args,**kw)
    cases=[]
    def test(name,expected,actual):
        check(expected==actual,name+" "+str(actual))
        cases.append(name)
    # Fixtures at exact boundaries. Peer evidence and local evidence
    # cannot stand in for one another.
    begin()
    check(e(5000,READ,1,RUN_OK)==WATCHING,"local")
    test("no answers",FENCED,e(20000))
    check(w.words[-1]==1 and w.words[6]==origin+20000,"peer clock")
    begin()
    e(5000,ASK,1);e(7000,ANSWER,1,1)
    test("no observations",FENCED,e(20000))
    check(w.words[-1]==2,"local clock")
    for name,operation in [
        ("duplicate",lambda:e(4001,ANSWER,1,1)),
        ("unexpected number",lambda:e(4001,ANSWER,3,1)),
        ("missing proof",lambda:e(4001,ANSWER,2,0)),
        ("wrong binding",lambda:e(4001,ANSWER,2,1,owner=(37,2,0x701))),
        ("clock reversal",lambda:e(3999)),
        ("expired reply",lambda:e(20000,ANSWER,2,1)),
        ("remote timestamp",lambda:e(4001,ANSWER,2,1,since=3000)),
        ("new decoder",lambda:e(4001,READ,1,RUN_OK,owner=(37,1,0x702))),
        ("mute evidence lost",lambda:e(4001,READ,1,RUN_OK^1)),
        ("future sample",lambda:e(4001,READ,1,RUN_OK,since=4002))]:
        begin()
        e(0,ASK,1);e(2000,ASK,2);e(4000,ANSWER,1,1)
        got=operation()
        test(name,True,got in (UNKNOWN,FENCED))
        check(e(20001,ANSWER,2,1)!=WATCHING and e(20002,BIND,quality=FREE)!=WATCHING,"revived")
    begin()
    test("third outstanding",FENCED,max(e(0,ASK,1),e(100,ASK,2),e(200,ASK,3)))
    for flag in (1,2,4,8,16,32,64):
        begin();e(20000)
        test("missing local proof "+str(flag),UNKNOWN,e(21000,TAKE,quality=FREE^flag))
    for name,op in [("missing final read",lambda:e(23000,FINAL,quality=FREE)),
                    ("unverified completion",lambda:e(24000,FINAL,quality=PROVEN,owner=(1,1,1))),
                    ("duplicate teardown",lambda:e(22000,TAKE,quality=FREE)),
                    ("stale readback",lambda:e(42000,FINAL,quality=PROVEN,since=22000)),
                    ("deadline",lambda:e(720000,FINAL,quality=PROVEN))]:
        begin();e(20000)
        check(e(21000,TAKE,quality=FREE)==STOPPING,"claim")
        test(name,UNKNOWN,op())
    begin();e(650000)
    check(w.words[6]==origin+20000,"late poll moved deadline")
    test("no remaining interval",UNKNOWN,e(700000,TAKE,quality=FREE))
    begin()
    # Reuse the actual C5 local read times. Echo times are synthetic.
    obs=json.loads((HERE/"direct-results.json").read_text())["isolated_c5"]["rows"]
    for i,(a,b,c,d) in enumerate(obs,1):
        check(e(a,ASK,i)==WATCHING and e(d,ANSWER,i,1)==WATCHING and
              e(d,READ,i,RUN_OK,since=a)==WATCHING,"recorded read "+str(i))
    test("eight second hard limit",FENCED,e(8000000))
    check(w.words[-1]==3,"extension")
    return cases

def matrix(lab):
    records=[]
    def trial(idx,name,want="quiet-held",op=0,delay=0,modifier=None):
        r=simulate(lab,idx,name,op,delay,modifier)
        check(r["state"]==want,str(r))
        if want!="quiet-held":check(not any(w=="standby" for _,w in r["issued"]),name+" extra write")
        records.append(r)
    for idx in (0,1):
        for name in ("lost","disconnect","replay"):trial(idx,name)
        for op in range(6,13):trial(idx,"delayed","quiet-held",op,100000)
        for op in (10,11):
            trial(idx,"never-returns","stuck",op,None)
            trial(idx,"long","unresolved",op,5000000)
        for name in ("lost-owner","no-identity","lost-guard","held-card"):
            trial(idx,name,"unresolved")
    for bit in range(6):
        trial(1,"missing-drain-"+str(bit),"unresolved",10,100000,
              lambda p:setattr(p.m,"flags",63^(1<<bit)))
    trial(1,"wrong-operation","unresolved",11,100000,lambda p:setattr(p.m,"mistag",1))
    for name,op,action in (
        ("partial-route",10,lambda p:p.m.edges.add("renderer")),
        ("decoder-active",11,lambda p:p.m.w(p.m.adec+10,1,1)),
        ("no-effect",6,lambda p:p.m.replies.update({(p.o.hdmi,"drop"):0})),
        ("changed-decoder",10,lambda p:p.m.w(DEC+0x24,p.o.decoder+1)),
        ("lost-mute",10,lambda p:setattr(p.g,"receiver_muted",False)),
        ("lost-ack",11,lambda p:p.m.no_reply.add((p.ident[2],"mute-output")))):
        trial(1,name,"unresolved",op,100000,lambda p:setattr(p.m,"return_hook",action))
    trial(1,"near-limit","quiet-held",10,640000)
    trial(1,"not-enough-time","unresolved",10,680000)
    return records

def main():
    lab=LossLab()
    guards=clocks(lab.clock)
    print("Clock checks",len(guards),flush=True)
    rows=matrix(lab)
    print("Driver cases",len(rows),flush=True)
    sensitivity=[]
    for idx in (0,1):
        for cost in (0,50,100,150,250,375,490,500,510,650,750,900,950,999,1000,1250,1500,2500,5000):
            r=simulate(lab,idx,"sensitivity",cost=cost)
            # A read may time out between recovery steps. simulate() already
            # requires every write to be in order, with the hold intact and
            # no result published. Never treat a partial stop as confirmed.
            check((r["state"]=="quiet-held" and r["elapsed_us"]<700000) or
                  (r["state"]=="unresolved" and "late" in r["reasons"] and
                   all(worker=="primary" for _,worker in r["issued"]) and
                   not r["readbacks"]),"incorrect timing result")
            sensitivity.append(r)
            print(idx,cost,r["state"],r["elapsed_us"],flush=True)
    src=["loss_lab.py","loss_link.c","peer_guard.c","validate_loss.py","blocked_link.c",
         "blocked_lab.py","hardware.c","driver_link.c","timeout_guard.c","direct-results.json"]
    d=dict(target=lab.pins,adapter=lab.adapter,clock=lab.clock_info,
           scope="Offline ARM64 model. DSP, lease, interlock, owner and time are simulated.",
           clock_cases=guards,summary=dict(Counter(r["state"] for r in rows)),cases=rows,
           timing_sweep=sensitivity,
           hashes={n:sha256((HERE/n).read_bytes().replace(b"\r\n",b"\n")).hexdigest() for n in src})
    (HERE/"build/loss-tv.json").write_text(json.dumps(d,indent=2)+"\n",encoding="utf-8")
    print("PASS",len(rows),d["summary"])
if __name__=="__main__":main()
