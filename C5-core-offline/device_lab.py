"""High-level reference endpoint for comparison with the C5 hardware lab.
No SSH, network, real driver writes or access to process memory on a device.
"""
from struct import pack, unpack
from dataclasses import replace
import json

import validate as base
from firmware import check
from lg_audio import INPUT, OUT, DEC, SINK, STOP, GATE
from policy import SAMPLE, END, CLOSED, DECODER, OUTPUT, GRAPH, PROGRESS
from output import payload
from target import captured
from linux_lab import Lab

BUILD_ID=bytes.fromhex(json.loads(captured("C5-33.31.69-evidence.json"))["GNU_build_id"])
ORDER=("codec","mode","data-drop-mode","drop-output-data","start","drop")
HANDOFF=(0,1,1,1,0,1)
STOPPED_VALUES=(0,0,2,1,0,1)
OFFER,RESERVE,READY,FENCE,DROP,HALT,RESTORE,RELEASE,DEC_STOP,VERIFY=range(1,11)
STATUS=5


class Endpoint:
    """The simulated service is separate from both ARM64 Linux programs.
    The audio model performs the operations requested by the stop ELF.
    The PC Guard's recover() routine never runs on this path.
    """
    def __init__(self,guard,binaries,sink=None,*,initial_mute=True):
        self.g,self.m=guard,guard.m
        if sink:
            guard.owner=replace(guard.owner,sink=sink)
            guard.sink=sink
        self.bus=Lab(binaries,self.handle)
        self.begin=self.bus.origin
        self.o=o=guard.owner
        self.target=pack("<Q6I",self.begin,0x43350002,o.epoch,o.adec,o.hdmi,o.sink,0)
        self.changed=self.fenced=False
        self.route=base.FALLBACK
        self.bad={}
        self.fail=None
        self.seq=0
        if initial_mute:
            self.m.run(0xC6E510,1)  # Pre-existing eARC mute in synthetic banks.
        self.before=self.m.format_words()
        self.trace=[]

    def snapshot(self,request):
        g,m=self.g,self.m
        decoder=0
        props=STOPPED_VALUES  # synthetic stopped preflight
        if self.changed:
            decoder=m.r(DEC+0x24)
            props=tuple(g.model.values[k] for k in ORDER)
        # Pinned build, exclusive lab, unchanged EDID and simulated interlock.
        health=1|2|512|1024
        if m.mute_words()==(1,1,1): health|=4
        if g.renderer_muted and (not self.changed or g.model.renderer_muted): health|=8
        if g.receiver_muted: health|=16
        if not m.callback_count and all(a[0]==1 for a in m.arguments("earc_mute")): health|=32
        if not m.run(GATE): health|=64
        if m.format_words()==self.before: health|=128
        if (g.source_epoch==self.o.epoch and m.index==self.o.adec and g.sink==self.o.sink
            and m.r(INPUT+0x44)==self.o.hdmi and m.r(SINK+0x2c)==3
            and (not self.changed or decoder==self.o.decoder)): health|=256
        if self.fenced and g.p.state["phase"]==CLOSED: health|=2048
        if not m.edges and not m.r(OUT+0x38,1) and not m.r(OUT+0x11,1): health|=4096
        if not m.r(m.adec+10,1): health|=8192
        if (m.ingress=={"input"} and not m.r(INPUT+0x51,1) and m.r(INPUT+0x68,1)==1
             or not self.changed and not m.ingress): health|=16384
        answer=request+pack("<Q20s13I",self.bus.now,BUILD_ID,health,decoder,*props,*self.route)
        action=unpack("<I",request[32:36])[0]
        return self.bad.get(action,lambda r:r)(answer)

    def do(self,op):
        g,m=self.g,self.m
        g._owned()
        if op==FENCE:
            g.p.step(dict(m.view,event=END),g.packet)
            m.hold()
            self.fenced=True
        else:
            check(self.fenced and g.p.state["phase"]==CLOSED,"action before fence")
            check(m.mute_words()==(1,1,1),"mute drift")
            if op==DROP:
                g.model.write("drop",1)
            elif op==HALT:
                g.model.write("start",0)
            elif op==RESTORE:
                for k in ORDER:
                    g.model.write(k,g.snapshot[k])
            elif op==RELEASE:
                mark=len(m.props)
                check(m.earc_control(g.fallback)==0,"fallback")
                actual=[v for uid,k,v in m.props[mark:]
                        if uid==self.o.hdmi and k=="data-drop-mode=%d"]
                check(actual and all(v==2 for v in actual),"stock drop mode")
                g.model.values["data-drop-mode"]=actual[-1]
                self.route=g.fallback
            elif op==DEC_STOP:
                check(m.ctl(STOP)==0,"stop")
                check(not m.r(m.adec+10,1) and m.ingress=={"input"} and not m.edges,
                      "decoder still connected")
                g._owned()
                g.model.write("mode",0)
            else:
                check(op==VERIFY,"unknown operation")

    def handle(self,bus,req):
        check(len(req)==40 and req[:32]==self.target,"unbound operation")
        op,dec=unpack("<2I",req[32:])
        check(op==(self.trace[-1]+1 if self.trace else RESERVE),"repeated or skipped operation")
        check(dec in (0,self.o.decoder) and (op<=FENCE or dec==self.o.decoder),"wrong decoder")
        self.trace.append(op)
        if self.fail==("send",op):
            return False
        if op==READY:
            self.g.arm(100)
            self.changed=True
            self.route=(2,1,0,1,1)  # Only the link state is read back by the emulator.
            return True
        if op>=FENCE:
            try:
                self.do(op)
            except (OSError,ValueError):
                # No acknowledgement when ownership or a property operation failed.
                return True
        if self.fail!=("silence",op):
            response=self.snapshot(req)
            bus.data["stop",5].append(response)
        return True

    def feed(self,at,event,*,raw=None,observed=None,seq=None,modify=None,**updates):
        self.seq+=1
        sequence=self.seq if seq is None else seq
        def put():
            if not self.changed:
                # Telemetry arriving before the simulated activation has
                # no owner. Signal loss instead of inventing a device view.
                self.bus.closed.add(("watch",4))
                return
            g=self.g
            v=dict(self.m.view,event=event)
            if event==DECODER:
                v.update(adec_started=0,decoder_uid=0)
            elif event==GRAPH:
                v.update(graph=g.model.graph,dsp_mode=g.snapshot["mode"])
            elif event in (PROGRESS,STATUS):
                vals=g.model.values
                v.update(graph=g.model.graph,dsp_started=vals["start"],dsp_codec=vals["codec"],
                    dsp_mode=vals["mode"],drop=vals["drop"],output_drop=vals["drop-output-data"],
                    data_drop_mode=vals["data-drop-mode"],es_type=11,
                    source_frames=4096,es_in=8192,irq=4)
            v.update(updates)
            data=(payload(5) if raw is None else raw) if event==STATUS else b""
            record=(pack("<Q4I34I",self.begin+(at if observed is None else observed),
                         sequence,self.o.sink,3,len(data),*(v[k] for k in SAMPLE))
                    +data[:16].ljust(16,b"\0")+base.CORE)
            self.bus.data["watch",4].append(modify(record) if modify else record)
        self.bus.at(at,put)
        return self

    def prepare(self):
        return self.feed(10,DECODER).feed(20,OUTPUT).feed(30,GRAPH)

    def run(self):
        self.bus.data["stop",5].append(self.snapshot(self.target+pack("<2I",OFFER,0)))
        return self.bus.execute()

    def verified(self):
        g,m=self.g,self.m
        check(self.trace==list(range(RESERVE,VERIFY+1)) and self.fenced,"incomplete cleanup")
        check(tuple(g.model.values[k] for k in ORDER)==STOPPED_VALUES and
              tuple(g.snapshot[k] for k in ORDER)==HANDOFF,
              "stopped handoff differs")
        check(g.model.log[-9:]==[("drop",1),("start",0)]+[(k,g.snapshot[k]) for k in ORDER]+[("mode",0)],
              "wrong restore order")
        check(not m.edges and not m.r(m.adec+10,1) and m.ingress=={"input"}
              and not m.run(GATE) and not m.callback_count and not m.arguments("earc_format")
              and m.mute_words()==(1,1,1) and m.format_words()==self.before
              and all(a[0]==1 for a in m.arguments("earc_mute")),"unsafe terminal state")
        check("fenced" not in g.journal,"used the PC fallback instead of ARM64 recovery")
