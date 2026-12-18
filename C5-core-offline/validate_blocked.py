"""Reproducible local emulation of blocked C5 control operations."""
from collections import Counter
import json
from hashlib import sha256
from blocked_lab import Lab, StillBlocked, ADEC, OUTPUT
from firmware import check, HERE
from audio_port import CMD
from lg_audio import DEC
from c5_link import LEASE
from timeout_lab import SECOND, TRIPPED
from policy import CLOSED

def exercise(lab, case, idx, kind, wait, expected, change=None):
    p=lab.create(idx,kind,wait)
    m=p.m
    if change: change(p)
    stuck=False
    try:
        rc=p.run()
    except StillBlocked:
        stuck=True
        rc=None
    comp=dict(case=case,index=idx,operation=CMD[kind],blocked_us=wait,issued=m.issued,
              standby_queries=m.after_queries,reasons=p.recovery_reasons,driver_code=rc)
    if expected=="ordinary":
        check(rc==10 and p.cut_at is None and not m.revoked and p.actions==CMD[1:13],
              "unexpected trip "+str(comp))
        return dict(comp,outcome=expected)
    check(m.trip and m.timer.status==TRIPPED and m.revoked and p.fenced and
          p.g.p.state["phase"]==CLOSED and p.cut_at==m.trip["due"] and
          p.cut_at-m.trip["start"]==20000 and not m.r(LEASE+16) and
          not m.r(SECOND+16) and not p.bus.delivered and not m.timer.allow(p.o.sink),
          "failed cutoff "+str(comp))
    check(m.peripheral==[1,1] and not any(n and bit==0 and sent for n,bit,sent in m.stores),
          "unexpected release")
    names=[n for n,slot in m.issued]
    check(len(set(names))==len(names) and names.count(CMD[kind])==1,"duplicate mutation")
    if stuck:
        check(wait is None and m.inflight and not m.drain_done and not m.after_queries and
              (len(m.sent),len(m.queries),len(m.stores))==
              (m.trip["stamp"],m.trip["queries"],m.trip["stores"]),"acted under a stuck lock")
        if kind in (10,11):
            check(m.in_card and m.depth(OUTPUT if kind==10 else ADEC)==1,"card not held")
    else:
        check(rc==30 and m.drain_done and p.original_wake==m.trip["start"]+wait and
              not m.inflight and not m.in_card and p.returned_clean,
              "old worker was not terminal "+str(comp))
    end=p.rescue_end-p.cleanup_at*1000 if p.rescue_end is not None else None
    if p.recovered:
        check(p.prepared and not stuck and end<700000 and
              m.after_queries>=20 and names==CMD[6:13],"unverified stop")
    if not p.prepared:
        check(not m.after_queries,"queries before admission")
    result="stuck" if stuck else "muted-stop" if p.recovered else "unresolved"
    check(result==expected,"expected "+expected+" saw "+result+" "+str(comp))
    return dict(comp,cutoff_us=p.cut_at-m.trip["start"],outcome=result,
                elapsed_cleanup_us=end,held_at_timeout=m.trip["lock"])


def main():
    lab=Lab()
    rows=[]
    def run(*args):
        row=exercise(lab,*args)
        rows.append(row)
        print(len(rows),row["case"],row["operation"],row["outcome"],
              row.get("elapsed_cleanup_us"),row["reasons"],flush=True)

    for index in (0,1):
        for command in range(6,13):
            run("blocked",index,command,100000,"muted-stop")
        for command in (10,11):
            run("stock-long-wait",index,command,5000000,"unresolved")
            run("never-returns",index,command,None,"stuck")
    for t, outcome in ((19000,"ordinary"),(20000,"muted-stop"),(25000,"muted-stop"),
                       (650000,"muted-stop"),(679999,"muted-stop"),(680000,"unresolved"),
                       (695000,"unresolved"),(700000,"unresolved")):
        run("deadline",1,10,t,outcome)
        if t>=680000:
            check(rows[-1]["standby_queries"]==0,"late read at cleanup boundary")
    for bit in range(6):
        run("missing-proof-"+str(bit),1,11,100000,"unresolved",
            lambda p:setattr(p.m,"flags",63^(1<<bit)))
    run("stale-completion",1,10,100000,"unresolved",lambda p:setattr(p.m,"mistag",1))
    for case,kind,change in (
        ("new-owner",10,lambda p:setattr(p,"generation",2)),
        ("new-decode-id",11,lambda p:p.m.w(DEC+0x24,p.o.decoder+1)),
        ("lost-receiver-mute",10,lambda p:setattr(p.g,"receiver_muted",False)),
        ("lost-guard",10,lambda p:setattr(p,"interlock",False)),
        ("missing-dsp-effect",6,lambda p:p.m.replies.update({(p.o.hdmi,"drop"):0})),
        ("partial-route",10,lambda p:p.m.edges.add("renderer")),
        ("still-running",11,lambda p:p.m.w(p.m.adec+10,1,1)),
        ("acquisition-timeout",10,lambda p:p.m.no_reply.add((p.ident[2],"mute-output"))),
        ("unreliable-identity",11,lambda p:p.m.replies.update({(p.ident[3],"decoder-uid"):0})),
        ("late-verification",11,lambda p:setattr(p,"standby_us",1300))):
        run(case,1,kind,100000,"unresolved",lambda p:setattr(p.m,"return_hook",change))
    for r in rows:
        if r["case"] in ("partial-route","still-running","missing-dsp-effect",
                         "acquisition-timeout","unreliable-identity","late-verification"):
            check(not any(who=="standby" for name,who in r["issued"]),"follow-on write after uncertainty")
    summary=dict(Counter(r["outcome"] for r in rows))
    files=["blocked_link.c","blocked_lab.py","validate_blocked.py","driver_link.c",
           "hardware.c","timeout_guard.c","timeout_lab.py","pcm_locks.py","c5_link.py"]
    data=dict(scope="Offline saved C5 instructions, simulated card lock, timing, ownership, DSP, source permission and physical mute. No devices.",
              target=lab.pins,adapter=lab.adapter,deadline=lab.deadline,summary=summary,cases=rows,
              sha256_lf={f:sha256((HERE/f).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                         for f in files})
    (HERE/"build"/"blocked-validation.json").write_text(json.dumps(data,indent=2)+"\n")
    print("PASS",len(rows),summary)

if __name__=="__main__":
    main()
