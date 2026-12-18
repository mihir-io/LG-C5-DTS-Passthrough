"""C5 hardware endpoint exercised against stock ARM64 audio functions.
This offline harness has no device files, kernel access or network transport.
"""
from hashlib import sha256
from struct import pack,unpack
import subprocess

import validate as base
from device_lab import (Endpoint, BUILD_ID, ORDER, STOPPED_VALUES, OFFER, READY, FENCE,
                        VERIFY, DEC_STOP)
from firmware import HERE, check
from lg_audio import (INPUT, CONTROL, DEC, OUT, SINK, ROUTER, CODEC, START, STOP,
                      CONNECT, GATE, X0)
from output import OutputC5
from policy import MEM, Policy, synthetic, CLOSED, END
from transport import Transaction, simulated_input

GET_MUTE,PUT_MUTE,GET_ROUTE,GET_STOP=0xc49000,0xc540d4,0xc4a3e0,0xc40040
REAPPLY,HAL_HOLD=0xc2c1d4,0xc6e510
CMD=("complete hold-hal mixer-mute gain-in gain-out seal drop halt codec data route stop mode "
     "failed continue-local local-quiet").split()
PROP={6:("drop",1),7:("start",0),8:("codec",0),9:("drop-output-data",1),12:("mode",0)}
PREPARED,WATCH,LOST,PULSE=11,12,13,14
DATA,READ,ANSWER=MEM,MEM+512,MEM+1024

def compile_hardware():
    zig,version,env=base.toolchain()
    cmd=["cc","-target","aarch64-freestanding-none","-std=c11","-O2","-mgeneral-regs-only",
         "-Wall","-Wextra","-Werror","-ffreestanding","-fno-stack-protector","-fno-pie",
         "-nostdlib","-static","-Wl,-e,c5_hardware","-Wl,-u,c5_release_allowed",
         "-o","build/audio-port.elf","hardware.c"]
    subprocess.run([zig,*cmd],env=env,cwd=HERE,check=True)
    data=(base.BUILD/"audio-port.elf").read_bytes()
    return data,dict(compiler=version,args=cmd,sha256=sha256(data).hexdigest())


class PortCPU(Policy):
    entry="c5_hardware"

    def reset(self):
        self.vm.mem_write(DATA,bytes(256))

    def release_allowed(self,instance):
        return bool(self._run("c5_release_allowed",DATA,instance))

    def next(self,frame):
        check(len(frame)==192,"bad frame length")
        self.vm.mem_write(READ,frame)
        self.vm.mem_write(ANSWER,b"\xff"*152)
        code=self._run(self.entry,DATA,READ,ANSWER)
        result=bytes(self.vm.mem_read(ANSWER,152))
        kind,uid,*args=unpack("<7I",result[120:148])
        check(code==kind and code<len(CMD),"unrecognized audio request")
        check(not code or result[:120]==bytes(120),"premature acknowledgment")
        return code,uid,args,result[:120]


class Driver(OutputC5):
    # Original mixer lookup, output-control mute, delay and output-format entry.
    nested=OutputC5.nested.union({0xc4a8a4,0xc2c060,0xc2c120,0xc2c220})

    def reset(self,*args,**kwargs):
        super().reset(*args,**kwargs)
        self.reject_mute=False
        self.controller_mute=0

    def _instruction(self,u,pc,size,data):
        super()._instruction(u,pc,size,data)
        if pc==0xc2c090:  # call to the DSP request boundary
            uid,key,a,b=self.arguments("property")[-1][:4]
            check(uid==self.r(SINK+0x30) and a==b and a in (0,1),"mute arguments")
            check(self.props[-1][1]==r"mute-output=%d\mute-input=%d","unexpected property")
            if self.reject_mute:
                u.reg_write(X0,0xfffffffb)  # simulated DSP property failure
            else:
                self.controller_mute=a

    def get(self,entry,n):
        self.u.mem_write(CONTROL,bytes(512))
        check(self.run(entry,0,CONTROL)==0,"read control")
        return tuple(self.r(CONTROL+0x48+8*j,8) for j in range(n))

    def mute_output(self,mask,value):
        self.u.mem_write(CONTROL,bytes(512))
        self.w(CONTROL+0x48,mask,8)
        self.w(CONTROL+0x50,value,8)
        return self.run(PUT_MUTE,0,CONTROL)

    def levels(self,inputs):
        return (*self.mute_words(),self.get(GET_MUTE,14)[5],self.r(SINK+0x38,1),
                self.controller_mute,*inputs)


def uid(path):
    return int(path.rsplit("_",1)[1],16)


class AudioPort(Endpoint):
    """Feed low-level readbacks into a third, independent AArch64 CPU.
    Inherited methods only schedule mock telemetry and the controller pair.
    """
    def __init__(self,guard,binaries,port,topology,sink=None):
        super().__init__(guard,binaries,sink,initial_mute=False)
        self.port=port
        port.reset()
        m=self.m
        self.ident=[uid(topology[k]) for k in ("gain","bypass","control","decoder_bin")]
        m.w(SINK+0x30,self.ident[2])
        m.w(DEC+0x20,self.ident[3])
        # Simulated preflight. The read-only TrueHD capture cannot arm.
        for j,x in enumerate(base.FALLBACK):
            m.w(ROUTER+0x1d8+4*j,x)
        self.reads=0
        self.gains=[0,0]
        self.blocked=False
        self.interlock=True
        self.source_valid=True
        self.edid_unchanged=True
        self.exclusive=True
        self.actions=[]
        self.audit=[]
        self.fault=None
        self.last=None
        self.cold=STOPPED_VALUES
        self.build=BUILD_ID
        self.ignore_ddm=False
        self.failed_at=None
        self.delay=0
        self.failover=False
        self.pulses=0
        self.peer_alive=True
        self.cleanup_at=None
        self.last_proof=None
        self.arm_stream=True
        self.interrupt_after=None

    def observation(self,request,error):
        m,g,b,o=self.m,self.g,self.bus,self.o
        self.reads+=1
        selected=m.index
        route=m.get(GET_ROUTE,5)
        stopped=m.get(GET_STOP,4)[2*selected:2*selected+2]==(selected,1)
        levels=m.levels(self.gains)
        check(all(k in (0,1) for k in levels),"mute readback")
        mask=sum(x<<i for i,x in enumerate(levels))
        decoder=m.r(DEC+0x24)
        typed=pack("<Q6I",self.begin,0x43350002,g.source_epoch,selected,
                   m.r(INPUT+0x44),g.sink,0)
        attrs=(*self.ident[:2],m.r(SINK+0x30),m.r(DEC+0x20),decoder)
        actual=tuple(g.model.values[k] for k in ORDER) if g.model else self.cold
        owner=(m.r(SINK+0x2c)==3 and m.r(OUT+0x14)==0x20 and
               m.r(INPUT+0x30)==3 and (not self.changed or
               (m.r(m.adec+12)==8 and g.model.owner==(o.epoch,o.adec,o.hdmi,decoder))))
        external=(int(self.source_valid and (m.hdmi,m.rate,m.chan)==(4,48000,2))
                  |2*int(self.exclusive)
                  |16*int(g.receiver_muted)
                  |32*int(not m.callback_count and all(c[0]==1 for c in m.arguments("earc_mute")))
                  |64*int(not m.run(GATE))
                  |128*int(m.format_words()==self.before)
                  |256*int(owner)
                  |512*int(self.edid_unchanged)
                  |1024*int(self.interlock and g.renderer_muted))
        topo=0
        if self.fenced and (not self.changed or g.p.state["phase"]==CLOSED): topo|=2048
        if not m.edges and not m.r(OUT+0x38,1) and not m.r(OUT+0x11,1): topo|=4096
        if stopped and not m.r(m.adec+10,1): topo|=8192
        if (not self.changed and not m.ingress) or (m.ingress=={"input"} and
            not m.r(INPUT+0x51,1) and m.r(INPUT+0x68,1)==1): topo|=16384
        if self.changed:
            if not (topo&4096) and (m.edges!={"renderer","mixer"} or g.model.graph!=63):
                external &= ~2
            if not (topo&16384) and m.ingress!={"input","decoder"}:
                external &= ~256
        self.last=(levels,actual,route,topo)
        return (request+pack("<QQ",b.now,b.now-self.delay)+typed+self.build+
                           pack("<21I",self.reads,error,external,topo,mask,*attrs,*actual,*route))

    def act(self,kind,unit,args):
        g,m=self.g,self.m
        if kind==1:
            check(unit==self.o.sink and args[0]==1,"HAL target")
            m.run(HAL_HOLD,1)
        elif kind==2:
            check(unit==81 and args[:2]==[32,1],"unscoped mute")
            check(m.mute_output(*args[:2])==0,"mixer mute failed")
        elif kind in (3,4):
            check(unit==self.ident[0] and args[0]==1,"gain target")
            self.gains[kind-3]=1
        elif kind==5:
            check(unit==self.o.sink and args[0]==1,"seal")
            if self.changed:
                g.p.step(dict(m.view,event=END),g.packet)
            self.fenced=True
        elif kind in PROP:
            g._owned()
            key,want=PROP[kind]
            check(self.fenced and unit==self.o.hdmi and args[0]==want,"input target")
            g.model.write(key,want)
        elif kind in (10,11):
            g._owned()
            check(self.fenced and not g.model.values["start"] and g.model.values["drop"],
                  "unsafe release")
            mark=len(m.props)
            if kind==10:
                check(unit==92 and tuple(args)==base.FALLBACK and
                      m.earc_control(args)==0,"fallback route")
            else:
                check(unit==22 and args[0]==m.index and not any(args[1:]) and
                      m.ctl(STOP)==0,"decoder stop")
            # Apply the stock driver's property requests to the same DSP
            # the test uses. Do not silently retain the old handoff values.
            for instance,spec,value in m.props[mark:]:
                if instance==self.o.hdmi:
                    key=spec.split("=")[0]
                    check(key in ORDER,"unknown shutdown effect")
                    if key=="data-drop-mode" and self.ignore_ddm:
                        continue
                    g.model.write(key,value)
        else:
            raise AssertionError("unexpected request")

    def exchange(self,req):
        error=0
        op=unpack("<I",req[32:36])[0]
        for _ in range(24):
            kind,unit,args,proof=self.port.next(self.observation(req,error))
            if kind==0:
                self.audit.append((op,*self.last))
                return proof
            if kind in (14,15):
                check(op in (LOST,PULSE),"unexpected local command")
                if kind==14:
                    continue
                self.failover=True
                self.bus.closed.add(("stop",5))
                return None
            if kind==13:
                self.failed_at=(op,tuple(self.actions),self.last)
                self.blocked=True
                return None
            self.actions.append(CMD[kind])
            if self.fault==("ignore",kind):
                continue
            if self.fault==("error",kind):
                error=1
                continue
            self.act(kind,unit,args)
            error=int(self.fault==("ack",kind))
        raise AssertionError("unbounded endpoint command")

    def local(self,op,decoder=0):
        return self.exchange(self.target+pack("<2I",op,decoder))

    def input_model(self):
        return simulated_input(self.m)

    def activate(self):
        # Replay the earlier separately validated admission and routing
        # decisions. The port must independently accept the DSP handoff.
        o,g,m=self.o,self.g,self.m
        m.guarded=True
        check(m.ctl(CONNECT,8)==0,"connect")
        m.policy,m.packet=g.p,g.packet
        m.view=synthetic(o.adec,epoch=o.epoch)
        check(m.ctl(CODEC,48)==0 and m.ctl(START)==0,"admit")
        check(m.earc_control(g.fallback)==0,"route")
        g.model=self.input_model()
        g.snapshot=dict(g.model.values)
        self.changed=True
        self.route=g.fallback
        g._owned()
        if not self.local(PREPARED,o.decoder):
            return
        if self.interrupt_after is not None:
            writes=[("codec",5),("mode",1),("data-drop-mode",1),
                    ("drop-output-data",0),("start",1),("drop",0)]
            for k,v in writes[:self.interrupt_after]:
                g.model.write(k,v)
            return
        g.tx=Transaction(g.p,m.view,g.packet,g.model)
        g.tx.prepare()
        self.local(WATCH,o.decoder)

    def handle(self,bus,req):
        op=unpack("<I",req[32:36])[0]
        self.trace.append(op)
        if self.blocked or self.failover or not self.peer_alive:
            return True
        if op==FENCE and self.changed and self.interrupt_after is None:
            # Sample again before accepting any terminal event. A detected
            # mute loss disqualifies it even if the last pulse was healthy.
            if not self.local(PULSE):
                return True
        if op==FENCE:
            self.cleanup_at=bus.now
        response=self.exchange(req)
        if not response:
            return True
        if op==READY:
            if self.arm_stream: self.activate()
            self.schedule_check()
        else:
            if op>=FENCE: self.last_proof=bus.now
            bus.data["stop",5].append(response)
        return True

    def competing_release(self,instance):
        # The simulator can ask for approval *before* a stock operation.
        # No such driver boundary has been established on the television.
        if not self.port.release_allowed(instance):
            return False
        if instance==self.o.sink:
            self.m.run(REAPPLY,SINK)
        elif instance==self.ident[2]:
            self.m.mute_output(32,0)
        elif instance==self.ident[0]:
            self.gains=[0,0]
        return True

    def schedule_check(self):
        self.bus.at(self.bus.now-self.begin+20,self.pulse)

    def pulse(self):
        if self.failover or self.blocked or self.trace[-1:]==[VERIFY]:
            return
        self.pulses+=1
        # Once sealed, a healthy supervisor owns the remaining steps.
        # The 100 ms setup limit must never preempt a later normal stop.
        if not self.peer_alive:
            self.local(LOST)
        elif self.fenced:
            if (self.cleanup_at is None or self.last_proof is None or
                  self.bus.now-self.last_proof>=100 or self.bus.now-self.cleanup_at>=700):
                self.local(LOST)
        elif self.changed and self.interrupt_after is None:
            self.local(PULSE)
        elif self.bus.now-self.begin>=100:
            self.local(LOST)
        if self.blocked or self.failover:
            self.bus.closed.add(("stop",5))
        else:
            self.schedule_check()

    def run(self):
        offer=self.local(OFFER)
        if offer:
            self.bus.data["stop",5].append(offer)
        else:
            self.bus.closed.add(("stop",5))
        return self.bus.execute()

    def verified(self):
        m=self.m
        check(not self.blocked and self.fenced and self.audit[-1][0]==VERIFY,"no proof")
        check(self.last==((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800),"wrong stopped state")
        check(not m.edges and not m.r(m.adec+10,1) and not m.run(GATE) and not m.callback_count
              and m.format_words()==self.before and all(x[0]==1 for x in m.arguments("earc_mute")),
              "unsafe recovery")
        if self.changed:
            check(m.ingress=={"input"} and self.g.p.state["phase"]==CLOSED,
                  "ingress not released")
        check("fenced" not in self.g.journal,"PC guard took over")
