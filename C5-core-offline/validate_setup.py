"""Offline only. A blocked setup must never issue source permission."""
import json
from hashlib import sha256
from unicorn import UC_HOOK_CODE
from blocked_lab import Lab, SerialDriver, StillBlocked, ADEC, OUTPUT
from c5_link import LEASE, STATE, REASONS
from firmware import check, HERE
from lg_audio import CONNECT, CODEC, START, EARC_CTL
from timeout_lab import StartupStopped, SECOND
from policy import CLOSED, IDLE, END, DECODER, Action, synthetic

# Last instruction before the observed unlock call, after a setter may
# have changed state. Only the emulator's current audio run is measured.
STAGES = {
    "mute":    (0xc5426c,OUTPUT,None),
    "connect": (0xc477ac,ADEC,CONNECT),
    "codec":   (0xc46380,ADEC,CODEC),
    "start":   (0xc45978,ADEC,START),
    "route":   (0xc52a1c,OUTPUT,EARC_CTL),
}

class SetupDriver(SerialDriver):
    def __init__(self,*args):
        super().__init__(*args)
        for addr,_,_ in STAGES.values():
            check(int.from_bytes(self.image[addr:addr+4],"little")==
                  (0x94000000|((0xffe760-addr)//4)),"setup lock release changed")
            self.u.hook_add(UC_HOOK_CODE,self.before_unlock,begin=addr-4,end=addr-4)

    def reset(self,*a,**kw):
        self.phase=None
        self.observed=[]
        self.failed_stage=None
        self.returned=False
        super().reset(*a,**kw)

    def before_unlock(self,u,pc,size,data):
        p=self.owner
        if not p or p.changed or not self.phase: return
        name=next(n for n,(end,_,_) in STAGES.items() if end-4==pc)
        _,lock,entry=STAGES[name]
        check(self.slot==STATE and self.depth(lock)==1 and not self.revoked and
              not p.g.model and not p.bus.delivered,"setup order at "+name)
        self.observed.append(name)
        if name!=self.phase: return
        self.failed_stage=name
        self.in_card=self.inflight=self.revoked=True
        now=max(p.bus.now*1000,self.r(LEASE,8))
        # No source permission has been granted. Permanently deny setup
        # on timeout. The active-session watchdog would need an owner
        # which might not exist yet. The preflight clock is simulated.
        self.w(LEASE+16,0)
        self.w(LEASE,now+20000,8)
        p.cut_source(now+20000)
        # A policy may already have accepted a decoder even before the
        # HDMI model exists. Close that private event policy as well.
        if p.g.p.state["phase"] not in (IDLE,CLOSED):
            check(self.policy is p.g.p and self.view is not None,"lost startup owner")
            p.g.p.step(dict(self.view,event=END),p.g.packet)
        self.mark=len(self.sent),len(self.stores),len(self.queries)
        if self.block_us is None: raise StillBlocked()
        self.w(LEASE,now+self.block_us,8)

    def finish_request(self):
        check(all(self.depth(a)==0 for a in (ADEC,OUTPUT)),"unlock not observed")
        self.inflight=self.in_card=False
        self.returned=True

    def execute_driver(self,entry):
        at=self.phase and STAGES[self.phase][2]==entry and self.starting
        try:
            super().execute_driver(entry)
        finally:
            if at and self.failed_stage and self.block_us is not None:
                self.finish_request()
        if at and self.failed_stage:
            # Return from this one request is terminal, regardless of rc.
            raise StartupStopped()

    def link_call(self,name,packet):
        rc,reply=super().link_call(name,packet)
        if self.failed_stage=="mute" and not self.returned:
            check(name=="c5_link_commit" and rc==REASONS.index("lease-lost") and
                  reply==bytes(152),"late mute accepted")
            self.finish_request()
        return rc,reply

def test_setup(lab,idx,stage,stall):
    p=lab.create(idx,10,stall)
    m=p.m
    m.phase=stage
    try:
        rc=p.run()
        check(stall is not None and m.returned and not m.in_card and p.blocked,
              "setup did not terminate "+str((stage,m.observed,rc,p.reasons)))
    except StillBlocked:
        check(stall is None and not m.returned and m.in_card and
              m.depth(STAGES[stage][1])==1,"unexpected outstanding writer")
    check(m.observed==list(STAGES)[:list(STAGES).index(stage)+1] and
          m.failed_stage==stage and m.revoked and p.fenced and p.cut_at is not None and
          not m.r(LEASE+16) and not m.r(SECOND+16) and
          not p.g.model and not p.changed and not p.bus.delivered and not p.prepared and
          not p.recovered and m.mark==(len(m.sent),len(m.stores),len(m.queries)),
          "acted after incomplete setup "+str((stage,m.observed,p.reasons)))
    phase=p.g.p.state["phase"]
    check(phase in (IDLE,CLOSED) and ("stop",5) in p.bus.closed,"event policy still active")
    if stage in ("codec","start","route"):
        check(phase==CLOSED,"revoked decoder remained accepted")
        # Replay a fresh, otherwise admissible event on the old session.
        plan=p.g.p.step(synthetic(idx,epoch=p.o.epoch,event=DECODER),p.g.packet)
        check(plan["action"]==Action.STOCK and p.g.p.state["phase"]==CLOSED,
              "late request revived setup")
    return dict(index=idx,stage=stage,blocked_us=stall,returned=m.returned,
                event_policy="closed" if phase==CLOSED else "never opened",
                last_step=m.observed[-1],source_started=p.changed,reason=p.reasons,
                outcome="setup-denied" if m.returned else "setup-stuck")

def main():
    lab=Lab(SetupDriver)
    rows=[test_setup(lab,idx,stage,stall)
          for idx in (0,1) for stage in STAGES for stall in (20000,100000,5000000,None)]
    data=dict(scope="Simulated preflight. No source permission. An incomplete setup can leave changed state.",
              target=lab.pins,adapter=lab.adapter["sha256"],cases=rows,
              sha256_lf=sha256((HERE/"validate_setup.py").read_bytes().replace(b"\r\n",b"\n")).hexdigest())
    (HERE/"build"/"setup-validation.json").write_text(json.dumps(data,indent=2)+"\n")
    print("PASS",len(rows),"setup cases, zero admissions and zero recovery claims")

if __name__=="__main__":
    main()
