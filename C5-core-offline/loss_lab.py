"""PC emulation only. Local loss detection and the pinned C5 audio replay."""
import subprocess
from hashlib import sha256
from struct import pack,unpack_from
from blocked_lab import Lab,SerialDriver,StillBlocked,LEASE,STATE,SECOND,CMD,ADEC,OUTPUT
from firmware import check,HERE
from device_lab import STOPPED_VALUES
from audio_port import LOST
from lg_audio import DEC
from policy import CLOSED,Policy,MEM
import validate as base

def compile_local(name,entry,files,extra=()):
    zig,version,env=base.toolchain()
    dest="build/"+name+".elf"
    cmd=["cc","-target","aarch64-freestanding-none","-std=c11","-O2","-mgeneral-regs-only",
         "-Wall","-Wextra","-Werror","-ffreestanding","-fno-stack-protector","-fno-pie",
         "-nostdlib","-static","-Wl,-e,"+entry,*extra,"-o",dest,*files]
    subprocess.run([zig,*cmd],env=env,cwd=HERE,check=True)
    data=(HERE/dest).read_bytes()
    return data,dict(compiler=version,args=cmd,sha256=sha256(data).hexdigest())

class LossLab(Lab):
    def __init__(self):
        code,info=compile_local("c5-loss","c5_link_prepare",["loss_link.c","hardware.c"],
             ["-Wl,--image-base=0x4000000","-Wl,-u,c5_link_commit","-Wl,-u,c5_release_allowed",
              "-Wl,-u,c5_takeover","-Wl,-u,c5_after_return"])
        # Other historical test programs still use their original binary.
        super().__init__(driver=lambda image,mod,prior,timer:SerialDriver(image,mod,code,timer))
        self.adapter=info
        guard,self.clock_info=compile_local("c5-peer-clock","c5_peer_clock",["peer_guard.c"])
        self.clock=Peer(guard)

BIND,ASK,ANSWER,READ,CHECK,DROP,TAKE,FINAL,FAIL=range(1,10)
UNUSED,WATCHING,FENCED,STOPPING,QUIET,UNKNOWN=range(6)
RUN_OK,FREE,PROVEN=15,127,255

class Peer(Policy):
    entry="c5_peer_clock"
    def reset(self):
        self.vm.mem_write(MEM,bytes(96))
        self.owner=(37,1,0x701)

    def send(self,t,op=CHECK,seq=0,quality=0,since=None,owner=None):
        if since is None:since=0 if op==ANSWER else t
        self.vm.mem_write(MEM+128,pack("<6IQ",op,*(owner or self.owner),seq,quality,since))
        result=self._run(self.entry,MEM,t,MEM+128)
        check(result==self.words[-2],"watchdog result")
        return result

    @property
    def words(self):
        return unpack_from("<8Q8I",self.vm.mem_read(MEM,96))

    def begin(self,t,idx,uid,epoch,generation):
        self.reset()
        self.owner=(epoch,generation,uid)
        check(idx in (0,1) and self.send(t,BIND,quality=FREE)==WATCHING,"reserve")

def quiet(p):
    m=p.m
    return (p.failover and (not p.blocked or p.recovered) and p.fenced and
            m.peripheral==[1,1] and m.mute_words()==(1,1,1) and not m.edges and
            m.ingress=={"input"} and not m.r(m.adec+10,1) and
            p.last==((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800) and
            m.format_words()==p.before and p.g.p.state["phase"]==CLOSED and
            not p.bus.delivered and not m.held_back)

def simulate(lab,idx,case="lost",operation=0,delay=0,modifier=None,cost=100):
    p=lab.create(idx,operation,delay)
    m=p.m
    clock=lab.clock
    if modifier:modifier(p)
    origin=(p.begin+4)*1000
    result=dict(slot=idx,case=case,operation=CMD[operation] if operation else None,delay_us=delay)
    def begin():
        check(p.changed and not p.fenced and m.peripheral==[1,1] and
              p.interlock and p.g.receiver_muted and p.o.decoder==m.r(DEC+0x24),
              "missing modeled reservation")
        clock.begin(origin,idx,p.o.decoder,p.o.epoch,p.generation)
    p.bus.at(4,begin)
    # The two tasks exchange health echoes only. No network packet can
    # set a clock, request a stop operation or grant a driver write.
    events=[(0,ASK,1,0),(3,ANSWER,1,1),(5,READ,1,RUN_OK),(6,ASK,2,0),
            (9,ANSWER,2,1),(12,ASK,3,0),(13,READ,2,RUN_OK),(15,ANSWER,3,1)]
    if case=="disconnect":
        events.append((16,DROP,0,0))
    elif case=="replay":
        events.append((16,ANSWER,3,1))
    else:
        events.extend([(18,ASK,4,0),(21,READ,3,RUN_OK),(24,ASK,5,0),
                       (29,READ,4,RUN_OK),(32,CHECK,0,0)])
    def event(t,op,seq,q):
        absolute=origin+t*1000
        state=clock.send(absolute,op,seq,q,absolute-3000 if op==READ else None)
        if t<events[-1][0]:
            check(state==WATCHING,"premature cutoff")
            return
        check(state==FENCED and clock.words[6]==absolute,"missed peer cutoff")
        result.update(trip_us=t*1000,cause=clock.words[-1])
        # Stop producing observations immediately and close the local
        # decision first. No ack, remote state or user action is required.
        p.peer_alive=False
        p.cleanup_at=p.bus.now
        if case=="lost-owner": p.generation+=1
        if case=="no-identity": m.w(DEC+0x24,0)
        if case=="lost-guard": p.interlock=False
        facts=FREE
        if case=="held-card":facts &= ~16
        if case=="lost-guard":facts &= ~4
        key=(p.o.epoch,p.generation,m.r(DEC+0x24))
        if clock.send(absolute,TAKE,quality=facts,owner=key)!=STOPPING:
            p.cut_source(absolute)
            p.blocked=True
            return
        # Use the existing private local cleanup path. The peer has
        # disappeared so the controller's success result must stay empty.
        m.dsp_us=p.standby_us=cost  # Injected time per simulated DSP reply.
        p.local(LOST)
    for ev in events:
        p.bus.at(4+ev[0],lambda ev=ev:event(*ev))
    stuck=False
    try:
        rc=p.run()
        check(rc==30 and not p.bus.delivered,"interrupted trial reported success")
    except StillBlocked:
        stuck=True
        check(m.inflight and not m.drain_done and m.in_card and not m.after_queries,
              "follow-on call under lock")
    check("trip_us" in result and p.fenced and p.g.p.state["phase"]==CLOSED,
          "missing event fence")
    cut=clock.words[6]
    at=max(cut,m.r(LEASE,8),m.r(SECOND,8))
    if stuck: at=cut+700000
    recovered=quiet(p) and not stuck
    # The last status pair comes exclusively from the local emulator.
    if recovered:
        check(at<cut+700000,"cleanup overran the original window")
        proof=p.last_capture*1000
        check(clock.send(at,FINAL,quality=PROVEN,since=proof)==QUIET,"stale confirmation")
    else:
        check(clock.send(at,FAIL)==UNKNOWN,"unsafe confirmation")
    last=clock.words
    for op in (ANSWER,BIND,DROP,TAKE,FINAL):
        check(clock.send(at+5000,op,1,FREE)==last[-2] and clock.words==last,"revived")
    check(m.peripheral==[1,1] and not p.bus.delivered and
          not any(n and bit==0 and sent for n,bit,sent in m.stores),"hold lost")
    issued=[name for name,slot in m.issued]
    check(issued==CMD[6:6+len(issued)],"skipped or repeated write")
    check(not recovered or issued==CMD[6:13],"missing cleanup")
    if case in ("lost-owner","no-identity","lost-guard","held-card"):
        check(not issued and not recovered,"write without a valid owner")
    if case=="lost-ack":
        check(not any(slot=="standby" for _,slot in m.issued),"standby write without proof")
    return dict(result,elapsed_us=at-cut,issued=m.issued,readbacks=m.after_queries,cost_us=cost,
                state="quiet-held" if recovered else "stuck" if stuck else "unresolved",
                reasons=p.recovery_reasons+p.reasons)
