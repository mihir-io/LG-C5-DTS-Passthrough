"""Run driver_link.c and unmodified C5 audio instructions in one private VM.
No system-level driver interface is registered. All bindings are lab-local.
"""
from hashlib import sha256
from io import BytesIO
from struct import pack,unpack
import subprocess
import zlib

import validate as base
from elftools.elf.elffile import ELFFile
from unicorn import UC_PROT_READ,UC_PROT_EXEC
from unicorn.arm64_const import UC_ARM64_REG_SP as SP, UC_ARM64_REG_X30 as LR, UC_ARM64_REG_PC as PC
from audio_port import AudioPort,GET_MUTE,PUT_MUTE,GET_ROUTE,GET_STOP,HAL_HOLD,CMD,ORDER
from driver_transport import BusDriver,GET,SET,SCRATCH,MUTE_ADDR,QUEUE
from firmware import HERE,check
from lg_audio import INPUT,EARC_CTL,STOP,X0,RETURN,LINK,word_at
from policy import Policy,MEM,END
from target import verify,label

TEXT=0x4000000
STATE=0x4500000
OBS=STATE+1024
RESULT=STATE+2048
LEASE=STATE+3072
BIND=(GET_MUTE,PUT_MUTE,GET_ROUTE,EARC_CTL,GET_STOP,STOP,GET,SET,HAL_HOLD)
REASONS=("ok","unbound","wrong-scope","mute-disagreement","route-disagreement",
         "decoder-state","property-disagreement","decoder-identity","snapshot-changed",
         "late","endpoint-declined","driver-error","out-of-order","lease-lost")


def compile_link(*,timeout_lab=False):
    zig,version,env=base.toolchain()
    cmd=["cc","-target","aarch64-freestanding-none","-std=c11","-O2","-mgeneral-regs-only",
         "-Wall","-Wextra","-Werror","-ffreestanding","-fno-stack-protector","-fno-pie",
         "-nostdlib","-static","-Wl,--image-base=0x4000000","-Wl,-e,c5_link_prepare",
         "-Wl,-u,c5_link_commit","-Wl,-u,c5_release_allowed","-o","build/c5-link.elf",
         "driver_link.c","hardware.c"]
    if timeout_lab:
        cmd[cmd.index("build/c5-link.elf")]="build/c5-standby.elf"
        cmd.extend(["-DC5_TIMEOUT_LAB","-Wl,-u,c5_takeover"])
    subprocess.run([zig,*cmd],env=env,cwd=HERE,check=True)
    data=(HERE/cmd[cmd.index("-o")+1]).read_bytes()
    return data,dict(compiler=version,args=cmd,sha256=sha256(data).hexdigest())


class Boundary(Policy):
    """Separate copy of the predicate to service concurrent simulated I/O."""
    entry="c5_link_prepare"

    def allow(self,driver,uid):
        self.vm.mem_write(MEM,bytes(driver.u.mem_read(STATE,256)))
        return bool(self._run("c5_release_allowed",MEM,uid))


class LinkedDriver(BusDriver):
    slot=STATE
    def __init__(self,image,module,elf):
        self.target=verify(image,module)
        config=zlib.decompress(image[image.index(b"IKCFG_ST")+8:],31)
        check(b"CONFIG_HZ=250" in config.splitlines(),"driver timer frequency")
        for at,name,read,write in ((0x14c8170,"Mute Output",GET_MUTE,PUT_MUTE),
                (0x14c4dd8,"Adec Stop",GET_STOP,STOP),
                (0x14c84e0,"Sndout EARC Outputtype",GET_ROUTE,EARC_CTL)):
            check(label(image,at)==name and [word_at(image,at+n,8)-LINK for n in (32,40)]
                  ==[read,write],"incorrect mixer binding")
        super().__init__(image)
        self.gate=Boundary(elf)
        self.symbols=self.gate.func
        f=ELFFile(BytesIO(elf))
        self.u.mem_map(TEXT,0x100000)
        for seg in f.iter_segments():
            if seg["p_type"]=="PT_LOAD":
                addr=seg["p_vaddr"]
                check(TEXT<=addr<addr+seg["p_memsz"]<TEXT+0x100000 and
                      not seg["p_flags"]&2,"invalid link image")
                self.u.mem_write(addr,seg.data())
        table,=f.get_section_by_name(".symtab").get_symbol_by_name("lab_audio")
        check(table["st_size"]==8*len(BIND) and TEXT<=table["st_value"]<TEXT+0x100000-72,
              "bad binding table")
        self.u.mem_write(table["st_value"],pack("<9Q",*BIND))
        self.u.mem_protect(TEXT,0x100000,UC_PROT_READ|UC_PROT_EXEC)
        self.u.mem_map(STATE,0x10000)
        self.reset(connected=False)

    def reset(self,*a,**kw):
        super().reset(*a,**kw)
        self.dsp_us=0
        if hasattr(self,"gate"):
            self.u.mem_write(STATE,bytes(4096))
            self.u.mem_write(LEASE,pack("<Q4I",0,1,1,1,0))

    def _instruction(self,u,pc,size,data):
        if pc<TEXT:
            super()._instruction(u,pc,size,data)

    def _mail(self,u,pc,args):
        if self.dsp_us:
            clock=self.slot+3072
            self.w(clock,self.r(clock,8)+self.dsp_us,8)
        return super()._mail(u,pc,args)

    def account_wait(self,ticks):
        super().account_wait(ticks)
        # The original wait code has already selected the number of ticks.
        clock=self.slot+3072
        self.w(clock,self.r(clock,8)+ticks*4000,8)

    def vetoed(self,channel,unit):
        super().vetoed(channel,unit)
        # A veto during the last property wait must invalidate that pair.
        self.w(self.slot+3072+20,len(self.held_back))

    def _set(self,uid,buf,size):
        # A model capability. Only the virtual DSP has a change counter.
        if uid==self.r(INPUT+0x44) and self.r(LEASE+24):
            self.w(LEASE+24,(self.r(LEASE+24)+1)&0xffffffff)
        return super()._set(uid,buf,size)

    def execute_link(self,name):
        self.u.emu_start(self.symbols[name],RETURN,count=90000)

    def link_call(self,name,packet):
        check(len(packet)==224 and name in ("c5_link_prepare","c5_link_commit"),"bad ABI")
        slot=self.slot
        obs,result_at,lease=slot+1024,slot+2048,slot+3072
        self.u.mem_write(obs,packet)
        # Advance the independent clock only on a new snapshot. Preserve
        # faults injected between the two reads, including clock reversal.
        wall=int.from_bytes(packet[40:48],"little")*1000
        if name=="c5_link_prepare":
            self.w(lease,max(wall,self.r(lease,8)),8)
        self.u.mem_write(result_at,bytes(152))
        for i in range(29):
            self.u.reg_write(X0+i,0)
        for i,arg in enumerate((slot,obs,result_at,lease)):
            self.u.reg_write(X0+i,arg)
        self.u.reg_write(SP,self.stack_top-16)
        self.u.reg_write(LR,RETURN)
        self.execute_link(name)
        check(self.u.reg_read(PC)==RETURN and self.u.reg_read(SP)==self.stack_top-16,"bad link return")
        expected=QUEUE if slot==STATE else self.parked_ticket
        check(self.r(QUEUE,8)==expected==self.r(QUEUE+8,8) and
              self.waiting is None and self.remaining is None,"incomplete DSP request")
        rc=self.u.reg_read(X0)&0xffffffff
        result=bytes(self.u.mem_read(result_at,152))
        check(rc<len(REASONS) and (not rc or not any(result)),"unexpected proof")
        return rc,result

    def input_property(self,key,value):
        # Test stream preparation only. The recovery path uses C dispatch.
        check(key in ORDER and (key,value) in (("codec",5),("mode",1),("data-drop-mode",1),
              ("drop-output-data",0),("start",1),("drop",0)),"unexpected preparation")
        addr=SCRATCH+0x500
        self.u.mem_write(addr,(key+"=%d\0").encode())
        unit=self.r(INPUT+0x44)
        check(self.run(SET,unit,addr,value)==0 and self.query(unit,key)==(0,value),
              "unconfirmed preparation")

class ConnectedPort(AudioPort):
    """Replace the high-level action mock with linked, two-read driver I/O."""
    def __init__(self,guard,binaries,route):
        m=guard.m
        super().__init__(guard,binaries,m.gate,route)
        self.generation=1
        self.caps=127  # All capabilities are simulated, never inferred from the TV.
        self.guard_available=True
        self.between=None
        self.reasons=[]
        self.last_capture=self.begin
        self.sampling_duration_us=[]
        self.control_records=[]
        self.gate_events=[]
        self.decoder_from_dsp=guard.owner.decoder
        m.seed(self.o.hdmi,dict(zip(ORDER,self.cold)))
        m.seed(self.ident[0],{"mute-input":0,"mute-output":0})
        m.seed(self.ident[2],{"mute-output":0,"mute-input":0})
        m.arbiter=self.admit

    def admit(self,channel,uid):
        # Enforced at the virtual peripheral and DSP transaction boundary.
        # Callers in the stock CPU do not need to consult the gate.
        if channel=="earc":
            uid=self.o.sink
        ok=self.m.gate.allow(self.m,uid)
        self.gate_events.append((channel,uid,ok))
        return ok

    def activate(self):
        self.m.seed(self.ident[3],{"decoder-uid":self.decoder_from_dsp})
        super().activate()

    def input_model(self):
        model=super().input_model()
        before=model.write
        def apply(key,value):
            self.m.input_property(key,value)
            before(key,value)
        model.write=apply
        return model

    def mirror(self):
        m=self.m
        self.gains=[m.replies[self.ident[0],key] for key in ("mute-input","mute-output")]
        if self.g.model:
            for name in ORDER:
                self.g.model.values[name]=m.replies[self.o.hdmi,name]

    def sample_link(self,req,same=False):
        # Each acquisition gets its own timestamp. Include time consumed
        # by earlier requests in the caller's absolute and reply deadlines.
        self.sync_clock()
        if same:
            self.reads-=1
        else:
            self.last_capture=self.bus.now
        body=self.observation(req,0)
        m=self.m
        caps=self.caps if self.guard_available and m.arbiter==self.admit else 0
        return body+pack("<8I",caps,self.generation,len(m.held_back),
                         *(m.r(addr) for addr in MUTE_ADDR),*m.peripheral)

    def sync_clock(self):
        self.bus.now=max(self.bus.now,self.m.r(self.m.slot+3072,8)//1000)

    def schedule_check(self):
        # Schedule from observation start, not the end of the DSP waits.
        if self.fenced or self.interrupt_after is not None or not self.changed:
            super().schedule_check()
        else:
            self.bus.at(self.last_capture-self.begin+20,self.pulse)

    def exchange(self,req):
        op=unpack("<I",req[32:36])[0]
        for _ in range(24):
            packet=self.sample_link(req)
            status,result=self.m.link_call("c5_link_prepare",packet)
            check(not any(result),"exposed uncommitted command")
            if not status:
                if self.between:
                    self.between(self,op)
                fresh=self.sample_link(req,True)
                status,result=self.m.link_call("c5_link_commit",fresh)
            self.sync_clock()
            self.sampling_duration_us.append(self.m.r(self.m.slot+3072,8)-self.last_capture*1000)
            if status:
                self.failed_at=(op,tuple(self.actions),self.last)
                self.reasons.append(REASONS[status])
                self.blocked=True
                return None
            kind,unit,*args=unpack("<7I",result[120:148])
            check(kind<len(CMD) and (kind==0 or result[:120]==bytes(120)),"command leakage")
            if not kind:
                self.audit.append((op,*self.last))
                return result[:120]
            if kind==14:
                continue
            if kind==15:
                self.failover=True
                self.bus.closed.add(("stop",5))
                return None
            check(0<kind<13,"invalid actuation")
            self.actions.append(CMD[kind])
            self.control_records.append((kind,unit,args))
            if kind==5:
                # Close the companion event policy. Its readback is required.
                if self.changed:
                    self.g.p.step(dict(self.m.view,event=END),self.g.packet)
                self.fenced=True
            self.mirror()
        raise AssertionError("unbounded C5 link")

    def act(self,*args):
        raise AssertionError("high-level Python actuator may not substitute for the driver")

