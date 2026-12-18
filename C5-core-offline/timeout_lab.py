"""Offline driver-timeout lab. The watchdog and driver have separate CPUs.
The two driver workers have private registers, stacks, lease state and buffers.
They share the pinned driver image, DSP, output and stock request queue.
"""
from hashlib import sha256
from struct import pack,unpack_from
import subprocess

import validate as base
from firmware import HERE,check
from policy import Policy,MEM,CLOSED,END
from lg_audio import RETURN,INPUT,DEC,SINK,OUT,X0,PC,LR,CODEC
from c5_link import LinkedDriver,ConnectedPort,STATE,LEASE,REASONS
from driver_transport import QUEUE,SCRATCH,GET,RESPONSE
from audio_port import LOST,ORDER
from output import CTX,CFG,BANKS

SPARE=STATE+0x4000
SECOND=SPARE+3072
TRIGGER=SPARE+0x1000
PIN,POLL,FINISH,LOST_WORKER=range(1,5)
EMPTY,WAITING,IDLE_HELD,TRIPPED,LOCKED=range(5)
ALL=63

def build_timer(*,native=False):
    zig,version,env=base.toolchain()
    cmd=["cc","-std=c11","-O2","-Wall","-Wextra","-Werror","-fno-pie","-static",
         "timeout_guard.c"]
    if native:
        cmd+=["-target","x86_64-linux-musl","-Wl,-z,noexecstack","timeout_process.c",
              "device_io.c","-o","build/lab-deadline.elf"]
    else:
        cmd+=["-target","aarch64-freestanding-none","-nostdlib","-mgeneral-regs-only",
              "-ffreestanding","-fno-stack-protector","-Wl,-e,c5_alarm",
              "-Wl,-u,c5_permit_release","-o","build/c5-deadline.elf"]
    subprocess.run([zig,*cmd],env=env,cwd=HERE,check=True)
    data=(HERE/cmd[-1]).read_bytes()
    return data,dict(compiler=version,args=cmd,sha256=sha256(data).hexdigest())

class Deadline(Policy):
    entry="c5_alarm"

    def reset(self):
        self.vm.mem_write(MEM,bytes(104))
        self.status=EMPTY
        self.record=None

    def event(self,op,now,record=None):
        if record is not None: self.record=record
        check(len(self.record)==80,"alarm size")
        self.vm.mem_write(MEM+256,self.record)
        self.status=self._run(self.entry,MEM,MEM+256,now,op)
        return self.status

    def allow(self,uid):
        return bool(self._run("c5_permit_release",MEM,uid))

    @property
    def raw(self):
        return bytes(self.vm.mem_read(MEM,104))

    @property
    def due(self):
        return unpack_from("<Q",self.raw,88)[0]


class StartupStopped(Exception):
    """The lab will not continue the simulated stream setup."""


class TimedDriver(LinkedDriver):
    def __init__(self,image,module,elf,timer):
        self.primary_timer=Deadline(timer)
        self.startup_timer=Deadline(timer)
        super().__init__(image,module,elf)
        check("c5_takeover" in self.symbols,"wrong driver build")

    def reset(self,*a,**kw):
        self.slot=STATE
        self.stack_top=RETURN
        self.scratch=SCRATCH
        self.owner=None
        self.park=None
        self.parked_ticket=None
        self.delayed=None
        self.irq=False
        self.replied_early=False
        self.timer=self.primary_timer
        self.timer.reset()
        self.startup_timer.reset()
        self.starting=False
        self.early=False
        self.secondary_expired=False
        self.fault_at_query=None
        self.tickets=[]
        self.revoked=False
        self.before_trip=None
        self.secondary_waits=[]
        self.active_request=None
        super().reset(*a,**kw)
        if hasattr(self,"gate"):
            self.u.mem_write(SPARE,bytes(8192))

    def _instruction(self,u,pc,size,data):
        # The standby has already linked its own request at this call.
        # Give a due older completion a turn before the new reply arrives.
        if (pc==0xc06584 and self.slot==SPARE and self.delayed and
                self.r(SECOND,8)>=self.delayed[0]):
            self.irq=True
            u.emu_stop()
            return
        super()._instruction(u,pc,size,data)

    def _mail(self,u,pc,args):
        if pc==0xc06584:
            if self.fault_at_query:
                self.fault_at_query(self,args[3],self._text(args[4]))
            self.tickets.append((self.slot,args[7],self.r(QUEUE+8,8)))
            if self.slot==SPARE:
                check(args[7]!=self.parked_ticket and self.r(QUEUE+8,8)==self.parked_ticket,
                      "standby displaced the blocked ticket")
        return super()._mail(u,pc,args)

    def format_words(self):
        # Channel setup can change fields other than the PCM/non-PCM bit.
        # Include all three channel-status words and both mirrored banks.
        # The lone mutable bit is the separately supervised mute request.
        bases=(CTX+0x38,BANKS[24]+0x10,BANKS[40])
        channels=tuple((self.r(b),self.r(b+4),self.r(b+8)&~0x40000) for b in bases)
        return super().format_words()+(channels,self.r(CFG+12),self.r(CFG+16),self.r(CFG+108))

    def wait(self,u,pc,ticks):
        if self.slot==SPARE:
            self.secondary_waits.append(ticks)
            # No third worker or recursive takeover. The prearmed mute
            # and source cutoff stay asserted through a second failed wait.
            end=self.r(SECOND,8)+(self.waiting[2] if self.waiting else ticks)*4000
            if end>=(self.owner.last_capture+20)*1000:
                self.secondary_expired=True
                self.w(SECOND+16,0)
            return super().wait(u,pc,ticks)
        if self.timer.status==WAITING:
            start=self.r(LEASE,8)
            duration=(self.waiting[2] if self.waiting else ticks)*4000
            if start+duration>=self.timer.due:
                check(not self.park and not self.revoked,"recursive wait")
                self.park=(pc,ticks,start,start+duration,self.waiting)
                u.emu_stop()
                return None
        return super().wait(u,pc,ticks)

    def execute_link(self,name):
        super().execute_link(name)
        if self.irq:
            self.irq=False
            _,(value,old,_)=self.delayed
            self.delayed=None
            current=self.r(QUEUE,8)
            check(current!=old==self.r(QUEUE+8,8) and self.r(current,8)==old,
                  "two pending tickets required")
            saved=self.u.context_save()
            self.stack_top-=0x10000
            self.run(RESPONSE,value,0,0,old)
            self.stack_top+=0x10000
            self.u.context_restore(saved)
            check(self.r(old+16,1)==1 and self.r(old+20)==value and
                  not self.r(current+16,1),"callback woke the wrong worker")
            self.replied_early=True
            self.u.emu_start(self.u.reg_read(PC),RETURN,count=90000)
        self.check_wait()

    def execute_driver(self,entry):
        if self.slot!=STATE or not self.starting or entry not in (CODEC,GET):
            return super().execute_driver(entry)
        # Standalone decoder allocation and HDMI start-up reads happen
        # outside the driver's paired observations. Cover each one too.
        p=self.owner
        p.sync_clock()
        p.last_capture=p.bus.now
        p.reads+=1
        self.early=entry==CODEC
        previous=self.timer
        self.timer=self.startup_timer
        self.timer.reset()
        now=max(p.bus.now*1000,self.r(LEASE,8))
        self.w(LEASE,now,8)
        self.u.mem_write(SPARE,bytes(self.u.mem_read(STATE,768)))
        if self.timer.event(PIN,now,p.reservation())==WAITING:
            super().execute_driver(entry)
            self.check_wait()
        p.sync_clock()
        if self.revoked or self.timer.event(FINISH,self.r(LEASE,8))!=IDLE_HELD:
            self.revoked=True
            self.w(LEASE+16,0)
            p.cut_source(self.r(LEASE,8))
            raise StartupStopped()
        self.timer=previous
        self.early=False
        p.reads-=1

    def check_wait(self):
        if self.slot!=STATE or not self.park: return
        pc,ticks,start,wake,reply=self.park
        self.park=None
        check(self.u.reg_read(PC)==pc and self.r(QUEUE,8)!=QUEUE,"not parked in GET")
        saved=self.u.context_save()
        self.parked_ticket=self.r(QUEUE,8)
        check(self.parked_ticket==self.r(QUEUE+8,8),"unexpected pending request")
        payload=bytes(self.u.mem_read(SCRATCH,32))
        self.waiting=None
        self.delayed=(wake,reply) if reply else None
        self.revoked=True
        when=max(start,self.timer.due)
        self.w(LEASE,when,8)
        self.w(LEASE+16,0)  # Revoke before the standby task gets any authority.
        self.owner.cut_source(when)
        self.slot=SPARE
        self.stack_top=RETURN-0x40000
        self.scratch=SCRATCH+0x4000
        self.u.mem_write(SECOND,pack("<Q",when)+bytes(self.u.mem_read(LEASE+8,20)))
        if self.before_trip: self.before_trip(self.owner)
        self.owner.takeover(when)
        # Both tasks are terminal. Keep the independent veto armed, but
        # neither lease may authorize another command after this attempt.
        self.w(LEASE+16,0)
        self.w(SECOND+16,0)
        check(self.r(QUEUE,8)==self.parked_ticket==self.r(QUEUE+8,8) and
              payload==bytes(self.u.mem_read(SCRATCH,32)),"damaged parked request")
        self.owner.rescue_end=self.r(SECOND,8)
        self.slot=STATE
        self.stack_top=RETURN
        self.scratch=SCRATCH
        self.u.context_restore(saved)
        self.delayed=None
        self.waiting=reply
        if self.replied_early:
            self.waiting=None
            self.waited_ticks+=reply[2]
            rc=ticks-reply[2]
        else:
            # Only charge the still-unaccounted portion of the parked wait.
            self.wait_credit=when-start
            rc=super().wait(self.u,pc,ticks)
            check(self.r(LEASE,8)==wake,"original wait changed")
        self.w(LEASE,max(wake,self.owner.rescue_end),8)
        if rc is not None:
            self.u.reg_write(X0,rc)
            self.u.reg_write(LR,pc+4)
            self.u.reg_write(PC,pc+4)
        mark=len(self.sent),len(self.stores),len(self.queries)
        self.u.emu_start(self.u.reg_read(PC),RETURN,count=90000)
        check(mark==(len(self.sent),len(self.stores),len(self.queries)),
              "revoked worker issued a request")
        self.owner.resumed=self.r(LEASE,8)
        self.owner.original_wake=wake

    def account_wait(self,ticks):
        if self.slot==STATE and getattr(self,"wait_credit",0):
            self.waited_ticks+=ticks
            self.w(LEASE,self.r(LEASE,8)+ticks*4000-self.wait_credit,8)
            self.wait_credit=0
        else:
            super().account_wait(ticks)

    def link_call(self,name,packet):
        p=self.owner
        watched=self.slot==STATE and p.changed and not self.revoked
        if watched and name=="c5_link_prepare":
            when=max(p.bus.now*1000,self.r(LEASE,8))
            record=p.reservation()
            if self.timer.event(PIN,when,record)!=WAITING:
                self.w(LEASE+16,0)
                self.revoked=True
                p.cut_source(when)
                return REASONS.index("lease-lost"),bytes(152)
            # No speculative command or in-progress step is copied later.
            self.u.mem_write(SPARE,bytes(self.u.mem_read(STATE,768)))
            self.active_request=record
        rc,data=super().link_call(name,packet)
        if watched and not self.revoked and (rc or name=="c5_link_commit"):
            when=self.r(LEASE,8)
            if self.timer.event(LOST_WORKER if rc else FINISH,when)!=IDLE_HELD:
                self.revoked=True
                self.w(LEASE+16,0)
                p.cut_source(when)
                return rc or REASONS.index("late"),bytes(152)
        return rc,data


class TimedPort(ConnectedPort):
    def __init__(self,guard,binaries,route):
        super().__init__(guard,binaries,route)
        self.m.owner=self
        self.conditions=ALL
        self.cut_at=self.rescue_end=self.resumed=None
        self.recovered=False
        self.at_trip=None
        self.recovery_reasons=[]
        self.on_trip=None
        self.standby_us=0
        self.primary_queries=None
        self.prepared=False

    def activate(self):
        self.m.starting=True
        try:
            super().activate()
        except StartupStopped:
            self.reasons.append("startup-stopped")
            self.blocked=True
        finally:
            self.m.starting=False

    def reservation(self):
        # This second source of identity is the lab's read-free ownership
        # record. No value comes from an asynchronous reply or a player.
        m=self.m
        owner=pack("<Q6I",self.begin,0x43350002,self.g.source_epoch,m.index,
                   m.r(INPUT+0x44),self.g.sink,0)
        conditions=self.conditions
        if not (self.guard_available and self.interlock and self.exclusive and
          self.edid_unchanged and self.g.receiver_muted and self.g.renderer_muted and
          (m.early or (self.g.model and self.g.model.owner==
           (self.o.epoch,self.o.adec,self.o.hdmi,self.o.decoder))) and
          m.r(INPUT+0x30)==3 and m.r(OUT+0x14)==32 and m.r(SINK+0x2c)==3 and
          self.generation==m.r(LEASE+8) and m.r(DEC+0x24)==(0 if m.early else self.o.decoder) and
          m.arbiter==self.admit and self.caps==127 and m.peripheral==[1,1] and
          m.format_words()==self.before):
            conditions=0
        return owner+pack("<2Q8I",self.last_capture*1000,(self.cleanup_at or 0)*1000,
          self.generation,m.r(LEASE+12),self.reads,m.r(DEC+0x24),self.ident[0],
          m.r(SINK+0x30),m.r(DEC+0x20),conditions)

    def admit(self,channel,uid):
        # Both gates must allow the release. The first is independent
        # of the original driver's stack, lease and DSP request queue.
        if channel=="earc": uid=self.o.sink
        return self.m.timer.allow(uid) and super().admit(channel,uid)

    def cut_source(self,when):
        if self.cut_at is None:
            self.cut_at=when
            self.bus.closed.add(("stop",5))
            if (self.changed or self.m.early) and self.g.p.state["phase"]!=CLOSED:
                self.g.p.step(dict(self.m.view,event=END),self.g.packet)
            self.fenced=True

    def takeover(self,when):
        m=self.m
        self.at_trip=(self.last,tuple(self.actions))
        self.primary_queries=len(m.queries)
        record=self.reservation()
        if m.timer.event(POLL,when,record)!=TRIPPED:
            self.recovery_reasons.append("unsafe-owner")
            return
        if m.early:
            self.recovery_reasons.append("allocation-unverified")
            return
        if self.on_trip: self.on_trip(self)
        if record!=self.reservation():
            self.recovery_reasons.append("changed-before-transfer")
            return
        m.u.mem_write(TRIGGER,m.timer.raw)
        m.w(SECOND+16,1)
        failed=m.run(m.symbols["c5_takeover"],SPARE,TRIGGER,LEASE,SECOND)
        if failed:
            self.recovery_reasons.append(REASONS[failed])
            return
        self.prepared=True
        m.dsp_us=self.standby_us
        self.reads-=1  # The interrupted pair never committed this serial.
        self.between=None
        self.sync_clock()
        # The last HDMI write can precede a stalled startup read. Treat
        # this as a proposal. Two fresh driver reads must still match.
        if m.starting: self.mirror()
        self.local(LOST)
        self.recovery_reasons.extend(self.reasons)
        self.recovered=self.failover and not self.blocked and self.fenced
        if self.recovered:
            check(m.peripheral==[1,1] and m.mute_words()==(1,1,1) and
                  not m.edges and m.ingress=={"input"} and not m.r(m.adec+10,1) and
                  self.last==((1,)*8,(0,0,2,1,0,1),base.FALLBACK,0x7800) and
                  tuple(m.replies[self.o.hdmi,k] for k in ORDER)==self.last[1] and
                  self.g.p.state["phase"]==CLOSED and m.format_words()==self.before and
                  not self.bus.delivered,"invalid local completion")
