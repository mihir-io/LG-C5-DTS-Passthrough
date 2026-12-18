"""Connect the typed C5 decisions directly to the saved ARM64 audio replay.

No SSH or driver installation. The nine audio callbacks exist only inside
the firmware model. The unbound case uses the actual empty link table.
"""
from hashlib import sha256
from io import BytesIO
import json
from struct import pack,unpack
from elftools.elf.elffile import ELFFile
import validate as base
from audio_readback import describe,load_signal
from audio_port import PREPARED,PULSE
from c5_link import ConnectedPort,LinkedDriver,STATE as LINK,LEASE,BIND
from device_lab import OFFER,RESERVE,READY,STATUS,STOPPED_VALUES,ORDER
from firmware import HERE,check,load
from lg_audio import INPUT,DEC
from loss_lab import compile_local
from policy import Policy,MEM,STATE,words,Action,PLAN,PROGRESS,GRAPH,END,SAMPLE,CLOSED,synthetic
from output import payload
from recovery import Guard,Identity
from build_device import BURST

ELF=HERE/"build"/"dts-guard.elf"
PTR=MEM+512
STAMP=MEM+1536
TELEM=MEM+2048
RESPONSE=MEM+4608
CODES=["valid","no binding","lease","expired","owner","unprepared","bad sample",
       "loss","terminal","callback","finished"]

def compile_guard():
    check(sha256(base.CORE).hexdigest()==BURST and base.DTS==base.CORE*750,"silent sample")
    (HERE/"build"/"silent.h").write_text("static const unsigned char silent[2048]={"+
        ",".join(map(str,base.CORE))+"};\n",encoding="ascii")
    return compile_local("dts-guard","c5_link_prepare",
        ["dts_guard.c","hardware.c","core.c","output.c"],
        ["-Wl,--image-base=0x4000000",*["-Wl,-u,"+k for k in ("c5_link_commit",
        "c5_release_allowed","c5_takeover","c5_after_return","c5_dts_bind","c5_dts_guard",
        "c5_dts_stopped","c5_dts_peer")]])

class Joint(Policy):
    entry="c5_link_prepare"
    def __init__(self,elf,m,bound=True):
        super().__init__(elf)
        self.m=m
        self.log=[]
        self.seq=0
        table,=ELFFile(BytesIO(elf)).get_section_by_name(".symtab").get_symbol_by_name("lab_audio")
        self.table=table["st_value"]
        check(not any(self.vm.mem_read(self.table,72)),"unexpected embedded addresses")
        if bound:
            vals=bytes(m.u.mem_read(self.table,72))
            check(unpack("<9Q",vals)==BIND,"emulated stock table")
            self.vm.mem_write(self.table,vals)

    def invoke(self,v=None,burst=None,event=b"",*,done=False,bind=False,fact=None):
        m=self.m
        self.vm.mem_write(PTR,bytes(m.u.mem_read(LINK,768)))
        self.vm.mem_write(STAMP,bytes(m.u.mem_read(LEASE,24)))
        if fact is not None:
            self.vm.mem_write(TELEM,pack("<6IQ",*fact))
            rc=self._run("c5_dts_peer",STATE,PTR,STAMP,TELEM,RESPONSE)
        elif bind:
            rc=self._run("c5_dts_bind",STATE,PTR,STAMP,RESPONSE)
        elif done:
            rc=self._run("c5_dts_stopped",STATE,PTR,STAMP,RESPONSE)
        else:
            if v is not None:
                self.seq+=1
                now=m.r(LEASE,8)//1000
                pkt=pack("<Q4I34I",now,self.seq,self.sink,3,len(event),*(v[k] for k in SAMPLE))
                self.vm.mem_write(TELEM,pkt+event.ljust(16,b"\x00")+burst)
            rc=self._run("c5_dts_guard",STATE,PTR,STAMP,TELEM if v is not None else 0,RESPONSE)
        self.request=bytes(self.vm.mem_read(RESPONSE+32,40))
        code,cause,hint=unpack("<3I",self.vm.mem_read(RESPONSE+72,12))
        plan=words(self.vm,RESPONSE,PLAN)
        check(code==rc and 0<=rc<=4 and (rc==2)==bool(any(self.request)),"terminal record")
        plan["action"]=Action(plan["action"])
        self.log.append([code,CODES[cause],plan["action"].name,hint])
        return plan

    def step(self,v,packet):
        if v["event"]==END:
            check(self.state["phase"]==CLOSED,"event fence missing")
            return dict(action=Action.RESTORE)
        return self.invoke(v,packet)

class JointPort(ConnectedPort):
    def peer(self,op,sequence=0,quality=0):
        when=0 if op==3 else self.m.r(LEASE,8)
        fact=(op,self.o.epoch,self.generation,self.o.decoder,sequence,quality,when)
        return self.g.p.invoke(fact=fact)["action"]

    def local(self,op,decoder=0):
        reply=super().local(op,decoder)
        if op==PREPARED and reply:
            # Inject the clock and peer measurements only in the firmware lab.
            for args in ((1,0,127),(2,1,0),(3,1,1),(4,1,15)):
                check(self.peer(*args)==Action.HOLD_MUTED,"clock did not bind")
            if self.interrupt_after is not None:
                v=dict(self.m.view,event=GRAPH,graph=self.g.model.graph,dsp_mode=1)
                check(self.g.p.step(v,base.CORE)["action"]==Action.PREPARE_DSP,"handoff")
        return reply

def run_case(m,elf,binaries,route,slot,case):
    m.reset(index=slot,connected=False)
    pol=Joint(elf,m,case!="unbound")
    pol.sink=int(route["sink"].split("_")[-1],16)
    owner=Identity(37,slot,m.r(INPUT+0x44),m.decoder_reply,pol.sink)
    p=JointPort(Guard(m,pol,base.CORE,owner=owner,fallback=base.FALLBACK),binaries,route)
    if case=="unbound":
        pol.invoke(bind=True)
        check(pol.log==[[0,"no binding","RESTORE",0]] and not p.actions,"unbound")
        return dict(case=case,slot=slot,events=pol.log,actions=[])
    for op in (OFFER,RESERVE,READY):
        check(p.local(op),"initial ownership")
    check(pol.invoke(bind=True)["action"]==Action.HOLD_MUTED,"reservation")
    if case=="loss-before-admission":
        p.peer(6)
    elif case=="late":
        m.w(LEASE,m.r(LEASE,8)+20000,8)
        p.sync_clock()
        pol.invoke(synthetic(slot,epoch=37),base.CORE)
    else:
        if case.startswith("partial-"):p.interrupt_after=int(case.split("-")[1])
        p.activate()
        check(not p.blocked and p.changed,"activation")
        def value(ev,**extra):
            d=dict(m.view,event=ev,graph=p.g.model.graph,es_type=11,source_frames=4096,
                   es_in=8192,irq=4,dsp_started=1,dsp_codec=5,dsp_mode=1,drop=0,
                   data_drop_mode=1,output_drop=0)
            d.update(extra)
            return d
        if case.startswith("partial-") or case=="loss":p.peer(6)
        elif case=="peer-expiry":
            start=m.r(LEASE,8)
            m.w(LEASE,start+10000,8)
            p.sync_clock()
            check(p.local(PULSE) and p.peer(4,2,15)==Action.HOLD_MUTED,"refresh local observation")
            m.w(LEASE,start+20000,8)
            p.sync_clock()
            p.peer(5)
            check(pol.log[-1][:2]==[2,"loss"],"peer timer did not fire")
        elif case=="bin":pol.invoke(value(PROGRESS,decoder_uid=p.ident[3]),base.CORE)
        elif case=="mismatch":pol.invoke(value(PROGRESS,dsp_codec=0),base.CORE)
        elif case in ("early","reverse"):
            pol.invoke(value(STATUS),base.CORE,payload(5))
            pol.invoke(value(PROGRESS,source_frames=4608,es_in=9216,
                       irq=3 if case=="reverse" else 5),base.CORE)
        else:
            pol.invoke(value(PROGRESS),base.CORE)
            pol.invoke(value(STATUS),base.CORE,payload(5 if case=="event" else 0))
    request=pol.request
    check(request==p.target+pack("<2I",13,0) and pol.log[-1][0]==2,"no stop request "+str((case,pol.log)))
    check(not any(x[3] for x in pol.log),"candidate before stop")
    p.peer_alive=False
    p.exchange(request)
    if p.changed:
        check(pol.log[-1]==[0,"finished","STOCK",0],"unexpected fallback re-entry "+str(pol.log))
    check(p.failover and p.fenced and not p.blocked and p.last[1]==STOPPED_VALUES and
          p.last[0]==(1,)*8 and p.last[2]==base.FALLBACK and p.last[3]==0x7800,
          "incomplete local recovery "+str((p.actions,p.reasons,p.last)))
    if case=="late-final":m.w(LEASE,m.r(LEASE,8)+700000,8)
    pol.invoke(done=True)
    check(pol.log[-1][0]==(4 if case=="late-final" else 3) and
          pol.log[-1][3]==int(case in ("event","early")),"result "+str(pol.log))
    check(not m.edges and not m.callback_count and not m.held_back and
          m.peripheral==[1,1] and not m.r(m.adec+10,1),"audio did not stop")
    return dict(case=case,slot=slot,events=pol.log,actions=p.actions)

def audit(elf):
    image,mod=load()
    m=LinkedDriver(image,mod,elf)
    binaries={k:(HERE/"build"/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
    route=describe(load_signal())
    cases=("event","loss","bin","mismatch","fallback","early","loss-before-admission",
           "late","late-final","unbound","reverse","peer-expiry",*["partial-"+str(i) for i in range(7)])
    return [run_case(m,elf,binaries,route,i,case) for i in (1,0) for case in cases]

if __name__=="__main__":
    code,info=compile_guard()
    rows=audit(code)
    print(len(rows),"firmware replay records, including two unbound declines")
    (HERE/"build"/"joint-guard.json").write_text(json.dumps(dict(build=info,cases=rows))+"\n")
