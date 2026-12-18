"""Offline validation of the C5 mute, readback and shutdown interface."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import sys
import unittest

DEST=Path(__file__).resolve().parent/"build/hardware-validation.json"
if __name__=="__main__":
    DEST.unlink(missing_ok=True)

import validate as base
from audio_port import (PortCPU,compile_hardware,Driver,AudioPort,CMD,REAPPLY,HAL_HOLD,
                        PUT_MUTE,GET_MUTE,GET_STOP,GET_ROUTE,LOST,WATCH)
from audio_readback import load_signal,describe
from build_device import build
from device_lab import (OFFER,RESERVE,READY,FENCE,RELEASE,DEC_STOP,VERIFY,STATUS,
                        HANDOFF,STOPPED_VALUES,RESTORE)
from firmware import HERE,load
from lg_audio import (ROUTER, EARC_CTL, STOP, INPUT, SINK, DEC, OUT, LINK, word_at)
from output import OutputPolicy
from policy import PROGRESS
from recovery import Guard, Identity
from target import label,verify

RESULT={}
ARMED_STOP,CANDIDATE,REFUSED,UNRESOLVED=0,10,20,30


def digest(path):
    return sha256((HERE/path).read_bytes().replace(b"\r\n",b"\n")).hexdigest()


class HardwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image,module=load()
        pinned=verify(image,module)
        RESULT["target"]={k:pinned[k] for k in ("model","firmware","build_id","kernel_sha256")}
        RESULT["programs"]=build()
        cls.binaries={k:(base.BUILD/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
        port,RESULT["audio_port"]=compile_hardware()
        cls.port=PortCPU(port)
        cls.m=Driver(image)
        cls.p=OutputPolicy(base.compile_policy(output_status=True))
        cls.signal=load_signal()
        cls.route=describe(cls.signal)
        RESULT["route"]=cls.route
        RESULT["outcomes"]={str(i):0 for i in (0,10,20,30)}

    def make(self,index=1,sink=0x03240001):
        self.m.reset(index=index,connected=False)
        self.p.reset()
        o=Identity(37,index,self.m.r(INPUT+0x44),self.m.decoder_reply,sink)
        return AudioPort(Guard(self.m,self.p,base.CORE,owner=o,fallback=base.FALLBACK),
                         self.binaries,self.port,self.route)

    def expect(self,p,expected):
        outcome=p.run()
        self.assertEqual(outcome,expected,(p.actions,p.failed_at,p.last))
        RESULT["outcomes"][str(expected)]+=1
        self.assertEqual(len(p.bus.delivered),int(expected==CANDIDATE))
        if expected in (ARMED_STOP,CANDIDATE):
            p.verified()
            self.assertFalse(p.failover or p.blocked)
        elif expected==REFUSED:
            self.assertFalse(p.changed)
        else:
            self.assertTrue(p.blocked or p.failover)
        self.assertNotIn("fenced",p.g.journal)
        self.assertFalse(p.m.callback_count)

    def test_01_readonly_source(self):
        r=self.route
        self.assertEqual(digest("audio-readback.json"),"e741594652f54bc7f959e928804ba1f57abd9bc3fc9bfc888bc72c54c413aa72")
        self.assertEqual((r["carrier"],r["codec"],r["adec"]),("MAT","TRUEHD",1))
        self.assertEqual((r["arc"],r["mixer_earc"]),([2,5,0,0,1],[2,6,0,0,0]))
        self.assertEqual((r["gain"],r["control"],r["sink"]),
                         ("gain_041b0001","outctrlbin_032e0002","output_arc_03240001"))
        self.assertIsNone(r["decoder_uid"])
        self.assertIsNone(r["hal_mute"])
        self.assertFalse(r["armable"])
        self.assertEqual(len(r["chain"]),17)
        for i in range(16):
            bad=deepcopy(self.signal)
            src=r["chain"][i]
            row=next(line for line in bad["links"] if line.startswith(src) and
                     r["chain"][i+1] in line)
            bad["links"].remove(row)
            with self.assertRaises(ValueError):
                describe(bad)
        for mode in ("branch","mixed","input","duplicate","old","width","sink"):
            x=deepcopy(self.signal)
            if mode=="branch": x["links"].append("gain_041b0001_out0 -> bypass_04160004_in0")
            if mode=="mixed": x["blocks"].append("mixer_0_out0 -> output_3_in0")
            if mode=="input": x["formatChecks"][0][2]="Codec=DTS"
            if mode=="duplicate": x["adec"][0]=x["adec"][1]
            if mode=="old": x["alsa"]["92"][2]=": values=2,1,0,0,1"
            if mode=="width": x["alsa"]["81"][2]=": values=1"
            if mode=="sink": x["links"].append("queue_03180001_out0 -> output_arc_03240001_in0")
            with self.assertRaises(ValueError,msg=mode):
                describe(x)
        saved=[v for v in base.ROWS if v["hdmi_codec"]=="DTS"]
        self.assertEqual(len(saved),35)
        for row in saved:
            self.assertEqual([row[k] for k in ("adec_started","dsp_started","dsp_codec","dsp_mode",
                       "dsp_drop","dsp_drop_mode","earc_alsa92")],["0","0","0","0","1","2","2,1,0,0,1"])
        RESULT["stopped_dts_measurements"]=len(saved)
        RESULT["negative_diagnostic_fixtures"]=23

    def test_02_actual_mixer(self):
        m=self.m
        for at,title,get,put in ((0x14c8170,"Mute Output",GET_MUTE,PUT_MUTE),
                (0x14c4dd8,"Adec Stop",GET_STOP,STOP),
                (0x14c84e0,"Sndout EARC Outputtype",GET_ROUTE,EARC_CTL)):
            self.assertEqual(label(m.image,at),title)
            self.assertEqual([word_at(m.image,at+n,8)-LINK for n in (32,40)],[get,put])
        for at,k in ((0x14c6090,5),(0x14c7558,3)):
            self.assertEqual((word_at(m.image,at+200),label(m.image,at+208),
                              word_at(m.image,at+216)),(32,"COMMON_ARC",k))
        for reject in (False,True):
            self.make()
            m.reject_mute=reject
            self.assertEqual(m.mute_output(32,1),0)
            self.assertEqual(m.get(GET_MUTE,14),tuple(int(i==5) for i in range(14)))
            self.assertEqual(m.controller_mute,int(not reject))
            self.assertEqual(m.mute_words(),(0,0,0))
            self.assertEqual(m.r(SINK+0x38,1),1)
        result={}
        self.make()
        m.run(HAL_HOLD,1)
        m.mute_output(32,1)
        result["before"]=m.levels([1,1])[:6]
        m.run(REAPPLY,SINK)
        result["after"]=m.levels([1,1])[:6]
        self.assertEqual(result["before"],(1,)*6)
        self.assertEqual(result["after"],(0,0,0,1,1,1))
        RESULT["stock_driver_probe"]=dict(reapply=result,control_reports_held_on_DSP_error=True,
            fields=["HAL 1","HAL 2","HAL 3","mixer 81 slot 5","output cache","modeled DSP controller"])

    def test_03_emulated_hardware(self):
        for index in (0,1):
            for sink in (0x03240001,0x03240003):
                for a,b in ((STATUS,PROGRESS),(PROGRESS,STATUS)):
                    p=self.make(index,sink).prepare().feed(50,a).feed(70,b)
                    self.expect(p,CANDIDATE)
                    self.assertEqual(p.actions,CMD[1:13])
                    self.assertGreaterEqual(p.pulses,3)
                    history={op:dsp for op,levels,dsp,route,topo in p.audit}
                    self.assertEqual(history[RESTORE],HANDOFF)
                    self.assertEqual(history[RELEASE],(0,1,2,1,0,1))
                    self.assertEqual(history[DEC_STOP],STOPPED_VALUES)
                    self.assertTrue(all(levels==(1,)*8 for _,levels,_,_,_ in p.audit))
                    self.assertTrue(p.port.release_allowed(0x032e0001))
                    for instance in (0,p.o.sink,p.ident[2],p.ident[0]):
                        self.assertFalse(p.port.release_allowed(instance))
        RESULT["replay"]=dict(qualified_pairs=8,adecs=[0,1],orders=["early","late"],
            hold_and_stop=CMD[1:13],preflight=STOPPED_VALUES,handoff=HANDOFF,
            stock_route_release=history[RELEASE],terminal=history[VERIFY])

    def test_04_setup_interruptions(self):
        paths={}
        for index in (0,1):
            for count in range(-1,7):
                p=self.make(index)
                p.arm_stream=count>=0
                p.interrupt_after=count
                p.bus.at(29,lambda:p.bus.closed.add(("stop",3)))
                self.expect(p,ARMED_STOP)
                self.assertEqual("drop" in p.actions,count==6)
                if count<0:
                    self.assertNotIn("route",p.actions)
                    self.assertNotIn("stop",p.actions)
                paths[str(count)]=p.actions[4:]
        RESULT["interruption_after_write"]=paths

    def test_05_bad_readbacks(self):
        for case in ("firmware","clock","port","binding","muted","receiver","isolated",
                     "DSP","generation","edid","kernel","route"):
            p=self.make()
            if case=="firmware": p.build=bytes(20)
            if case=="clock": p.delay=30
            if case=="port": p.m.w(INPUT+0x30,2)
            if case=="binding": p.m.w(INPUT+0x44,p.o.hdmi+1)
            if case=="muted": p.g.renderer_muted=False
            if case=="receiver": p.g.receiver_muted=False
            if case=="isolated": p.exclusive=False
            if case=="DSP": p.m.w(SINK+0x30,0)
            if case=="generation": p.g.source_epoch+=1
            if case=="edid": p.edid_unchanged=False
            if case=="kernel": p.interlock=False
            if case=="route": p.m.w(ROUTER+0x1dc,6)
            self.expect(p,REFUSED)
            self.assertEqual(p.actions,[],case)
        p=self.make()
        p.m.reject_mute=True
        self.expect(p,REFUSED)
        self.assertEqual(p.actions,["hold-hal","mixer-mute"])
        RESULT["refused_preflights"]=13

    def test_06_each_action_fails(self):
        for typ in ("ignore","error","ack"):
            for kind in range(1,13):
                with self.subTest(failure=typ,step=CMD[kind]):
                    p=self.make()
                    p.fault=(typ,kind)
                    if kind>4: p.prepare().feed(50,PROGRESS).feed(70,STATUS)
                    self.expect(p,REFUSED if kind<=4 else UNRESOLVED)
                    self.assertEqual(p.actions,CMD[1:kind+1])
                    self.assertTrue(p.blocked)
        RESULT["ignored_rejected_or_unconfirmed_actions"]=36

    def test_07_stop_loss_and_drift(self):
        for case in ("controller","observer","peer","hal","gain-in","gain-out","output","mask"):
            p=self.make().prepare().feed(50,PROGRESS).feed(90,STATUS)
            def disturb():
                if case=="controller": p.bus.closed.add(("stop",3))
                if case=="observer": p.bus.process["watch"].finish(-1)
                if case=="peer": p.peer_alive=False
                if case=="hal": p.m.run(REAPPLY,SINK)
                if case=="gain-in": p.gains[0]=0
                if case=="gain-out": p.gains[1]=0
                if case=="output": p.m.controller_mute=0
                if case=="mask": p.m.w(ROUTER+0xe8+5*12,0)
            p.bus.at(47,disturb)
            if case in ("controller","observer"):
                self.expect(p,ARMED_STOP)
                continue
            self.expect(p,UNRESOLVED)
            self.assertTrue(p.failover)
            self.assertFalse(p.blocked)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
            self.assertTrue(p.fenced)
            self.assertEqual(p.bus.now-p.begin,60)
            self.assertEqual(p.actions[-1],"mode")
            if case=="hal": self.assertEqual(p.actions.count("hold-hal"),2)
        RESULT["local_stop"]=dict(injected_ms=47,noticed_ms=60,heartbeat_ms=20,
             cases=6,success_reports=0,physical_mute_proven=False)

    def test_08_replaced_generation(self):
        cases=("input","controller","bin","decoder","sink","epoch","route","timestamp",
               "receiver","format","graph","source","EDID","gain","interlock","outputmask")
        for case in cases:
            p=self.make().prepare().feed(50,PROGRESS)
            def disturb():
                if case=="input": p.m.w(INPUT+0x44,p.o.hdmi+1)
                if case=="controller": p.m.w(SINK+0x30,0x032e0001)
                if case=="bin": p.m.w(DEC+0x20,0x230000a)
                if case=="decoder": p.m.w(DEC+0x24,p.o.decoder+1)
                if case=="sink": p.g.sink+=1
                if case=="epoch": p.g.source_epoch+=1
                if case=="route": p.m.w(ROUTER+0x1dc,6)
                if case=="timestamp": p.delay=21
                if case=="receiver": p.g.receiver_muted=False
                if case=="format": p.m.run(0xc6e1d4,1,48000)
                if case=="graph": p.g.model.graph=62
                if case=="source": p.source_valid=False
                if case=="EDID": p.edid_unchanged=False
                if case=="gain": p.ident[0]+=1
                if case=="interlock": p.interlock=False
                if case=="outputmask": p.m.w(OUT+0x14,1)
            p.bus.at(47,disturb)
            self.expect(p,UNRESOLVED)
            self.assertTrue(p.blocked)
            self.assertEqual(p.actions,CMD[1:5],case)
            self.assertEqual(len(p.g.model.log),6)
        RESULT["blocked_identity_or_health_changes"]=len(cases)

    def test_09_route_and_terminal_faults(self):
        for case in ("mixer","renderer","decoder","mode"):
            p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            if case=="mode": p.ignore_ddm=True
            else: p.bus.at(49,lambda:setattr(p.m,"stuck_disconnect",case))
            self.expect(p,UNRESOLVED)
            self.assertEqual(p.actions[-1],"stop" if case=="decoder" else "route")
            self.assertTrue(p.blocked)
        p=self.make()
        p.interrupt_after=2
        p.bus.at(5,lambda:p.g.model.values.update(codec=6))
        p.bus.at(12,lambda:p.bus.closed.add(("stop",3)))
        self.expect(p,UNRESOLVED)
        self.assertEqual(p.actions[-1],"seal")

    def test_10_local_after_supervisor_failure(self):
        # No observer, simulated socket scheduler or normal PC recovery call
        # participates in these local emergency decisions.
        for stop_after in (READY,FENCE,6,7,RELEASE,DEC_STOP):
            p=self.make()
            for op in (OFFER,RESERVE,READY):
                self.assertIsNotNone(p.local(op))
            p.activate()
            for op in range(FENCE,stop_after+1):
                self.assertIsNotNone(p.local(op,p.o.decoder))
            p.local(LOST)
            self.assertTrue(p.failover,(stop_after,p.failed_at))
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
            self.assertEqual(p.actions,CMD[1:13])
        for when in (21,8000):
            p=self.make()
            for op in (OFFER,RESERVE,READY): p.local(op)
            p.activate()
            p.bus.now+=when
            p.pulse()
            self.assertTrue(p.failover)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
        RESULT["independent_takeovers"]=8

    def test_11_competing_requests(self):
        p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
        decisions=[]
        def requests():
            for instance in (p.ident[2],p.o.sink,p.ident[0],0,0x032e0001):
                decisions.append(p.competing_release(instance))
        for t in (5,29,31,66,69):
            p.bus.at(t,requests)
        self.expect(p,CANDIDATE)
        self.assertEqual(decisions,[False,False,False,False,True]*5)
        self.assertEqual(p.actions,CMD[1:13])
        # Bypass the modeled gate in isolation one millisecond before the
        # paired event, after the 60 ms heartbeat. Never claim continuity.
        p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
        p.bus.at(69,lambda:p.m.run(REAPPLY,SINK))
        self.expect(p,UNRESOLVED)
        self.assertTrue(p.failover and p.fenced)
        self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
        RESULT["simulated_request_gate"]=dict(denied=20,unrelated=5,
            late_loss_suppressed_candidate=True,real_driver_connected=False)

    def test_12_cold_start_and_versions(self):
        for i in range(6):
            p=self.make()
            p.cold=tuple(x^int(i==j) for j,x in enumerate(p.cold))
            self.expect(p,REFUSED)
            self.assertFalse(p.actions)
        p=self.make()
        p.target=p.target[:8]+pack("<I",0x43350001)+p.target[12:]
        self.expect(p,REFUSED)
        self.assertFalse(p.actions)
        for i in range(-1,7):
            p=self.make()
            p.arm_stream=i>=0
            p.interrupt_after=i
            p.bus.at(6,lambda:setattr(p,"peer_alive",False))
            self.expect(p,UNRESOLVED)
            self.assertTrue(p.failover)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
        RESULT["peer_loss_mid_setup"]=8


if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(HardwareTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful(): sys.exit(1)
    RESULT.update(groups=result.testsRun,live_armed=False,receiver_tested=False,deployable=False,
        scope="Stock C5 instructions in emulation, synthetic register banks, DSP and interlock. Read-only signal reference.",
        codes={0:"quiesced",10:"quiesced and candidate",20:"declined",30:"no verified success"})
    sources=sorted([p for p in HERE.iterdir() if p.suffix in (".py",".h",".c")]
                   +[HERE/"audio-readback.json",HERE/"requirements.txt"])
    RESULT["source_sha256_lf"]={p.name:digest(p) for p in sources}
    DEST.write_text(json.dumps(RESULT,indent=2)+"\n",encoding="utf-8")
    print("Saved",DEST.name,RESULT["outcomes"])
