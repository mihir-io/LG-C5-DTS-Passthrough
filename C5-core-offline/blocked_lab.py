"""Local C5 fault injection. No live device, loader or device file access.
The wait is virtual. Only the saved audio instructions execute in Unicorn.
"""
from struct import pack, unpack_from
from hashlib import sha256
import subprocess
from unicorn import UC_HOOK_CODE

from audio_port import CMD, LOST, uid
from audio_readback import describe, load_signal
from build_device import build
from c5_link import LinkedDriver, LEASE, STATE, REASONS
from device_lab import STOPPED_VALUES, STATUS
from driver_transport import QUEUE, SCRATCH
from firmware import HERE, check, load
from lg_audio import DEC, INPUT, RETURN
from output import OutputPolicy
from pcm_locks import audit
from policy import CLOSED, PROGRESS
from recovery import Guard, Identity
from timeout_lab import (TimedDriver, TimedPort, build_timer, WAITING, TRIPPED, POLL,
                         SPARE, SECOND, TRIGGER)
import validate as base

DRAIN = TRIGGER+128
ADEC, OUTPUT, TICKETS = 0x226f630, 0x226f9a8, 0x2268538
# Stop points immediately after the instruction that acquires each mutex.
CONTROL = {0xc529f4:(10, OUTPUT), 0xc46c4c:(11, ADEC)}
PROPERTIES = {"drop=1":6, "start=0":7, "codec=0":8, "drop-output-data=1":9, "mode=0":12}


def make_link():
    zig,version,env=base.toolchain()
    cmd=["cc","-target","aarch64-freestanding-none","-std=c11","-O2","-mgeneral-regs-only",
         "-Wall","-Wextra","-Werror","-ffreestanding","-fno-stack-protector","-fno-pie",
         "-nostdlib","-static","-Wl,--image-base=0x4000000","-Wl,-e,c5_link_prepare",
         "-Wl,-u,c5_link_commit","-Wl,-u,c5_release_allowed","-Wl,-u,c5_takeover",
         "-Wl,-u,c5_after_return","-o","build/c5-serialized.elf","blocked_link.c","hardware.c"]
    subprocess.run([zig,*cmd],env=env,cwd=HERE,check=True)
    data=(HERE/"build/c5-serialized.elf").read_bytes()
    return data,dict(compiler=version,args=cmd,sha256=sha256(data).hexdigest())


class StillBlocked(Exception):
    """Stop the simulation at its deadline, leaving the call outstanding."""


class SerialDriver(TimedDriver):
    def __init__(self,*args):
        super().__init__(*args)
        for pc in CONTROL:
            self.u.hook_add(UC_HOOK_CODE,self._control,begin=pc,end=pc)

    def reset(self,*a,**kw):
        self.delay_kind=None
        self.block_us=100000
        self.in_card=False
        self.inflight=False
        self.drain_done=False
        self.trip=None
        self.return_hook=None
        self.flags=63
        self.mistag=0
        self.issued=[]
        self.after_queries=0
        self.delayed_kind=None
        super().reset(*a,**kw)

    def depth(self,addr):
        return sum((op=="lock")-(op=="unlock") for op,args in self.calls if args[0]==addr)

    def _control(self,u,pc,size,data):
        if not self.owner or not self.owner.fenced or not self.owner.changed:
            return
        kind, lock=CONTROL[pc]
        check(self.depth(lock)==1,"failed to observe held driver lock")
        self.delay(kind,lock)

    def _set(self,uid,buf,size):
        message=self.formatted[1]
        kind=PROPERTIES.get(message)
        rc=super()._set(uid,buf,size)
        if (kind and self.owner and self.owner.fenced and self.owner.changed and
            uid==self.r(INPUT+0x44) and not self.depth(ADEC) and not self.depth(OUTPUT)):
            self.delay(kind,None)
        return rc

    def _mail(self,u,pc,args):
        if self.slot==SPARE and self.drain_done:
            if pc==0xc06584:
                self.after_queries+=1
            return LinkedDriver._mail(self,u,pc,args)
        return super()._mail(u,pc,args)

    def delay(self,kind,lock):
        self.issued.append((CMD[kind],"primary" if self.slot==STATE else "standby"))
        if self.slot!=STATE or self.delay_kind!=kind or self.delayed_kind is not None:
            return
        self.delayed_kind=kind
        check(self.timer.status==WAITING and not self.revoked,"not under deadline")
        now=self.r(LEASE,8)
        due=self.timer.due
        if self.block_us is not None and now+self.block_us<due:
            self.w(LEASE,now+self.block_us,8)
            return
        self.inflight=True
        self.in_card=lock is not None
        # The separate timer touches no DSP, mixer or control. On either
        # side of this point a submitted setter may still take effect.
        self.revoked=True
        self.w(LEASE+16,0)
        self.w(LEASE,due,8)
        self.owner.cut_source(due)
        check(self.timer.event(POLL,due,self.active_request)==TRIPPED,"timer did not fire")
        self.trip=dict(kind=kind,start=now,due=due,lock="ADEC" if lock==ADEC else
                       "output" if lock==OUTPUT else "DSP setter",card_locked=lock is not None,
                       stamp=len(self.sent),queries=len(self.queries),stores=len(self.stores))
        check(not self.timer.allow(self.owner.o.sink),"mute released while waiting")
        if self.block_us is None:
            raise StillBlocked()
        self.w(LEASE,now+self.block_us,8)

    def link_call(self,name,packet):
        rc,result=super().link_call(name,packet)
        if self.slot==STATE and self.trip and not self.drain_done:
            check(name=="c5_link_commit" and rc and result==bytes(152),"late proof leaked")
            check(self.revoked and not self.r(LEASE+16),"original still authorized")
            self.inflight=False
            self.in_card=False  # Simulated outer control invocation returned.
            self.drain_done=True
            self.owner.after_return(rc)
        return rc,result


class SerialPort(TimedPort):
    def after_return(self,rc):
        m=self.m
        ret=m.r(LEASE,8)
        self.original_wake=ret
        # This point is after the original invocation, including its
        # DRIVER mutex releases, returned to the simulated card owner.
        self.returned_clean=all(m.depth(x)==0 for x in (ADEC,OUTPUT,TICKETS))
        self.returned_clean &= (m.r(QUEUE,8)==m.r(QUEUE+8,8)==QUEUE and
                                not (m.park or m.waiting or m.unanswered))
        if m.return_hook: m.return_hook(self)
        if rc!=REASONS.index("lease-lost") or not self.returned_clean:
            self.recovery_reasons.append("call-unresolved")
            return
        if self.reservation()!=m.active_request:
            self.recovery_reasons.append("changed-owner")
            return
        # No competing driver activity is permitted before this point.
        m.slot=SPARE
        m.scratch=SCRATCH+0x4000
        m.stack_top=RETURN-0x40000
        m.parked_ticket=QUEUE
        m.u.mem_write(SECOND,bytes(m.u.mem_read(LEASE,28)))
        m.w(SECOND+16,1)
        m.u.mem_write(TRIGGER,m.timer.raw)
        serial=unpack_from("<I",m.active_request,56)[0]
        bits=(int(not m.inflight) | 2*int(not m.in_card) |
              4*int(all(not m.depth(k) for k in (OUTPUT,ADEC,TICKETS))) |
              8*int(not (m.park or m.waiting or m.unanswered) and
                    m.r(QUEUE,8)==m.r(QUEUE+8,8)==QUEUE) |
              16*int(self.fenced and self.cut_at is not None and ("stop",5) in self.bus.closed) |
              32*int(self.reservation()==m.active_request))
        drain=pack("<Q6I",ret,bits & m.flags,m.r(LEASE+8),m.r(LEASE+12),
                   serial+m.mistag,m.trip["kind"],0)
        m.u.mem_write(DRAIN,drain)
        try:
            why=m.run(m.symbols["c5_after_return"],SPARE,STATE,TRIGGER,LEASE,SECOND,DRAIN)
            if why:
                self.recovery_reasons.append("drain-"+REASONS[why])
                return
            self.prepared=True
            self.between=None
            m.dsp_us=self.standby_us
            self.mirror()
            self.sync_clock()
            self.local(LOST)
            self.recovery_reasons.extend(self.reasons)
            self.recovered=self.failover and not self.blocked and self.fenced
            if self.recovered:
                check(m.peripheral==[1,1] and m.mute_words()==(1,1,1) and
                      not m.edges and m.ingress=={"input"} and not m.r(m.adec+10,1) and
                      self.last==((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800) and
                      m.format_words()==self.before and self.g.p.state["phase"]==CLOSED and
                      not self.bus.delivered and not m.held_back,"false recovered state")
        finally:
            self.rescue_end=m.r(SECOND,8)
            m.w(SECOND+16,0)
            m.w(LEASE,max(ret,self.rescue_end),8)
            m.slot=STATE
            m.scratch=SCRATCH
            m.stack_top=RETURN


class Lab:
    def __init__(self,driver=SerialDriver):
        image,module=load()
        self.pins=audit(image,module)
        self.programs=build()
        self.binaries={k:(base.BUILD/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
        elf,self.adapter=make_link()
        timer,self.deadline=build_timer()
        self.driver=driver(image,module,elf,timer)
        self.policy=OutputPolicy(base.compile_policy(output_status=True))
        self.route=describe(load_signal())

    def create(self,idx=1,kind=10,wait=100000):
        m=self.driver
        m.reset(index=idx,connected=False)
        m.delay_kind=kind
        m.block_us=wait
        self.policy.reset()
        owner=Identity(37,idx,m.r(INPUT+0x44),m.decoder_reply,uid(self.route["sink"]))
        guard=Guard(m,self.policy,base.CORE,owner=owner,fallback=base.FALLBACK)
        p=SerialPort(guard,self.binaries,self.route)
        p.standby_us=100
        return p.prepare().feed(50,PROGRESS).feed(70,STATUS)
