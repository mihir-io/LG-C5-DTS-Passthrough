"""Repeat offline C5 status, split-process deadline and recovery tests."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import sys
import unittest

DEST=Path(__file__).resolve().parent/"build/event5-validation.json"
if __name__=="__main__" and DEST.exists():
    DEST.unlink()

import validate as base
import validate_output as prior
from build_device import build,BURST
from device_lab import (Endpoint,RESERVE,OFFER,READY,FENCE,DROP,HALT,RESTORE,RELEASE,
                        DEC_STOP,VERIFY,STATUS)
from firmware import HERE
from lg_audio import HAL, INPUT
from output import Disposition, Finding, payload
from policy import FLAGS, PROGRESS, DECODER, OUTPUT

QUIET,CANDIDATE,REFUSED,UNKNOWN=0,10,20,30
RESULT={}
SINKS=(0x03240001,0x03240003)


def flip(i,mask=1):
    def f(buf):
        return buf[:i]+bytes([buf[i]^mask])+buf[i+1:]
    return f


class DeviceCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        RESULT["linux_ELF"]=build()
        cls.blobs={k:(base.BUILD/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
        prior.OutputCases.setUpClass()
        cls.tc=prior.OutputCases()
        RESULT["target"]={k:prior.RESULT["target"][k] for k in ("model","firmware","kernel_sha256")}
        RESULT["silent_burst_sha256"]=BURST
        RESULT["runs"]={str(k):0 for k in (QUIET,CANDIDATE,REFUSED,UNKNOWN)}

    def make(self,index=1,sink=SINKS[1]):
        return Endpoint(self.tc.fresh(index,arm=False),self.blobs,sink)

    def expect(self,e,code):
        result=e.run()
        self.assertEqual(result,code,(e.bus.records,e.bus.notices[-1:]))
        RESULT["runs"][str(code)]+=1
        self.assertLessEqual(e.bus.calls,{96,73,206,207,209,113,94})
        self.assertEqual(e.bus.delivered,[(9,e.bus.notices[-1])] if code==CANDIDATE else [])
        if code in (QUIET,CANDIDATE):
            e.verified()
            if code==CANDIDATE:
                self.assertEqual(e.bus.notices[-1][8],4)
                self.assertEqual(e.bus.notices[-1][11:14],(5,2,48000))
        elif code==REFUSED:
            self.assertFalse(e.changed)
            self.assertNotIn(FENCE,e.trace)
        else:
            self.assertTrue(e.changed)
        self.assertFalse(e.m.callback_count)
        self.assertTrue(all(a[0]==1 for a in e.m.arguments("earc_mute")))
        self.assertEqual(e.m.mute_words(),(1,1,1))
        return e.bus.now-e.bus.origin

    def test_01_core_policy(self):
        tc=self.tc
        for i in (0,1):
            for t,hit in ((469,True),(470,True),(471,False)):
                g=tc.fresh(i,progress=False)
                r=g.output(payload(5),**tc.envelope(g))
                self.assertEqual(r["disposition"],Disposition.WAIT_MUTED)
                self.assertEqual(r["finding"],Finding.EARLY_CORE)
                self.assertFalse(g.p.state["candidate"])
                self.assertEqual(g.p.state["last_ms"],100)
                g.progress(t,4096,8192,4)
                self.assertEqual(g.p.state["candidate"],int(hit))
                self.assertEqual(g.reason=="status-dts_core_candidate",hit)
                tc.stopped(g)
            for event in (0,5,6):
                g=tc.fresh(i,progress=False)
                g.output(payload(5),**tc.envelope(g))
                r=g.output(payload(event),**tc.envelope(g,sequence=2,now=241,observed_ms=240))
                self.assertEqual(r["finding"],Finding.CONFLICT)
                self.assertFalse(g.p.state["candidate"])
                tc.stopped(g)
            for t,expected in ((450,Finding.DTS_CORE_CANDIDATE),(451,Finding.STALE)):
                g=tc.fresh(i)
                r=g.output(payload(5),**tc.envelope(g,now=t,observed_ms=t))
                self.assertEqual(r["finding"],expected)
                tc.stopped(g)
            g=tc.fresh(i)
            g.poll(240)
            r=g.output(payload(5),**tc.envelope(g,now=239))
            self.assertEqual(r["finding"],Finding.STALE)
            tc.stopped(g)
            g=tc.fresh(i)
            g.model.graph=0
            r=g.output(payload(5),**tc.envelope(g))
            self.assertEqual(r["finding"],Finding.LATE)
            self.assertFalse(g.p.state["candidate"])
            tc.stopped(g)
        RESULT["event_window_inclusive_ms"]=250

    def test_02_correlated_orders(self):
        for i in (0,1):
            for sink in SINKS:
                for first,second in ((STATUS,PROGRESS),(PROGRESS,STATUS)):
                    e=self.make(i,sink).prepare().feed(50,first).feed(70,second)
                    self.assertEqual(self.expect(e,CANDIDATE),70)
                    self.assertEqual(e.bus.delivered[0][1][14:],
                                     (2,4,50,70) if first==STATUS else (2,5,70,50))
        RESULT["matched_orders"]=dict(adec=[0,1],sink_fixtures=[hex(s) for s in SINKS],
              orders=["event before first progress","event after progress"],
              stock_callbacks=0,unmute_requests=0,confirmed_physical_dts=False)

    def test_03_early_duplicate_and_stale(self):
        for when,expected in ((299,CANDIDATE),(300,CANDIDATE),(301,QUIET)):
            self.expect(self.make().prepare().feed(50,STATUS).feed(when,PROGRESS),expected)
            self.expect(self.make().prepare().feed(50,PROGRESS).feed(when,STATUS),expected)
        for event in (0,5,6,7):
            e=self.make().prepare().feed(50,STATUS).feed(60,STATUS,raw=payload(event))
            self.expect(e,QUIET)
        for invalid in (dict(observed=49),dict(observed=71),dict(seq=4),dict(seq=6),
                        dict(es_type=12),dict(irq=0),dict(es_in=0),dict(source_frames=512),
                        dict(irq=3),dict(es_in=8191),dict(source_frames=4095),
                        dict(dsp_codec=0),dict(output_drop=1),dict(graph=62)):
            self.expect(self.make().prepare().feed(50,STATUS).feed(70,PROGRESS,**invalid),QUIET)
        self.assertEqual(self.expect(self.make().prepare().feed(50,STATUS),QUIET),301)
        self.expect(self.make().feed(10,DECODER).feed(20,OUTPUT).feed(30,STATUS),QUIET)

    def test_04_unrelated_and_corrupt(self):
        changes=[dict(flags=FLAGS^(1<<bit)) for bit in range(14)]
        changes.extend({k:val} for k,val in dict(adec_open=0,adec_started=0,dsp_owner=0,
            selected_adec=0,hdmi_type=1,hz=44100,channels=8,port=5,connection=10,
            public_codec=0,output_mask=0,graph=62,dsp_started=0,dsp_codec=0,dsp_mode=0,
            speed=0,drop=1,output_drop=1,data_drop_mode=0,es_type=0,source_frames=4000,
            es_in=1,irq=1).items())
        changes.extend([dict(epoch=5),dict(dsp_uid=1),dict(decoder_uid=5),dict(adec=0),
            dict(seq=0),dict(seq=4),dict(observed=49),dict(observed=71),
            dict(raw=payload(5,hz=192000)),dict(raw=payload(5,channels=8)),
            dict(raw=payload(5,acmod=8)),dict(raw=b""),dict(raw=bytes(17)),
            dict(modify=flip(12)),dict(modify=flip(16)),dict(modify=flip(450)),
            dict(modify=lambda buf:buf[:-1]),dict(modify=lambda buf:buf+b"x")])
        changes.extend(dict(raw=payload(k)) for k in (0,1,2,3,4,6,7,8,11,48,0xffffffff))
        for change in changes:
            with self.subTest(params=str(change)):
                e=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS,**change)
                self.expect(e,QUIET)
        RESULT["rejected_or_other_events"]=len(changes)

    def test_05_independent_stop(self):
        results={}
        for case in ("controller","stop","observer","hung","feed","silent","concurrent"):
            e=self.make().prepare().feed(50,PROGRESS)
            b=e.bus
            if case=="controller" or case=="concurrent":
                b.at(70,lambda:b.closed.add(("stop",3)))
                if case=="concurrent":
                    e.feed(70,STATUS)
            if case=="stop": b.at(70,lambda:b.data["stop",3].append(b"stop"))
            if case=="observer": b.at(70,lambda:b.process["watch"].finish(-1))
            if case=="hung": b.at(70,lambda:setattr(b.process["watch"],"hung",True))
            if case=="feed": b.at(70,lambda:b.closed.add(("watch",4)))
            elapsed=self.expect(e,QUIET)
            self.assertEqual(elapsed,1551 if case in ("hung","silent") else 70,case)
            results[case]=elapsed
        e=self.make().prepare()
        for i in range(1,9):
            e.feed(1000*i,PROGRESS,source_frames=i*45056,es_in=i*180224,irq=i*88)
        results["deadline"]=self.expect(e,QUIET)
        self.assertEqual(results["deadline"],8000)
        e=self.make()
        e.bus.at(1,lambda:e.bus.closed.add(("stop",3)))
        self.assertEqual(self.expect(e,QUIET),1)
        RESULT["simulated_stop_ms_from_offer"]=results

    def test_06_preflight(self):
        for task,fd in (("stop",3),("stop",4),("stop",5),("watch",3),("watch",4)):
            e=self.make()
            e.bus.types[task,fd]=1
            self.expect(e,REFUSED)
        for op in (OFFER,RESERVE):
            for index in (8,28,32,48,68,72,76,88,100):
                e=self.make()
                e.bad[op]=flip(index)
                self.expect(e,REFUSED)
        for fail in (("send",RESERVE),("silence",RESERVE),("send",READY)):
            e=self.make()
            e.fail=fail
            self.expect(e,REFUSED)
        for fd in (3,4,5):
            e=self.make()
            e.bus.closed.add(("stop",fd))
            self.expect(e,REFUSED)

    def test_07_recovery_failures(self):
        total=0
        for op in range(FENCE,VERIFY+1):
            for fault in ("echo","build","owner","time","mute","send","silence","short"):
                e=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
                if fault in ("send","silence"):
                    e.fail=fault,op
                elif fault=="short":
                    e.bad[op]=lambda r:r[:-1]
                else:
                    e.bad[op]=flip({"echo":12,"build":48,"owner":72,"time":45,"mute":68}[fault])
                t=self.expect(e,UNKNOWN)
                self.assertEqual(e.trace[-1],op)
                self.assertEqual(t,170 if fault=="silence" else 70)
                total+=1
        # Readback mismatch with a successful command return.
        for op,index,mask in ((FENCE,69,8),(DROP,96,1),(HALT,92,1),(RESTORE,76,1),
                       (RESTORE,88,1),(RELEASE,100,1),(RELEASE,69,16),
                       (DEC_STOP,69,32),(VERIFY,69,64)):
            e=self.make().prepare().feed(50,STATUS).feed(70,PROGRESS)
            e.bad[op]=flip(index,mask)
            self.expect(e,UNKNOWN)
            self.assertEqual(e.trace[-1],op)
            total+=1
        for kind in ("write","readback"):
            for slot in range(8):
                e=self.make().prepare().feed(50,STATUS).feed(70,PROGRESS)
                e.bus.at(65,lambda:setattr(e.g.model,"fault",(kind,6+slot)))
                self.expect(e,UNKNOWN)
                self.assertNotIn(RELEASE,e.trace)
                total+=1
        RESULT["unresolved_faults"]=total

    def test_10_stuck_edges(self):
        for link in ("mixer","renderer","decoder"):
            e=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            e.bus.at(65,lambda:setattr(e.m,"stuck_disconnect",link))
            self.expect(e,UNKNOWN)
            self.assertIn(link,e.m.ingress|e.m.edges)
            self.assertEqual(e.trace[-1],DEC_STOP if link=="decoder" else RELEASE)

    def test_08_replacement_and_loss(self):
        for mode in ("mute","renderer","owner","format","disconnected","rewind"):
            e=self.make().prepare().feed(50,PROGRESS)
            def fail():
                if mode=="mute": e.g.receiver_muted=False
                if mode=="renderer": e.g.renderer_muted=False
                if mode=="owner": e.m.w(INPUT+0x44,0x999)
                if mode=="format": e.m.run(HAL,1,48000)
                if mode=="disconnected": e.bus.closed.add(("stop",5))
                if mode=="rewind": e.bus.skew["stop"]=-500
                e.bus.closed.add(("stop",3))
            e.bus.at(70,fail)
            self.expect(e,UNKNOWN)
            self.assertNotIn(DROP,e.trace)
            self.assertEqual(len(e.g.model.log),6)

    def test_09_isolated_format_experiment(self):
        # Separate from the device code. Use only the HAL in synthetic banks.
        for i in (0,1):
            g=self.tc.fresh(i)
            m=g.m
            for fmt in (0,1):
                self.assertEqual(m.run(HAL,fmt,48000),0)
                initial=m.format_words()
                self.assertEqual(initial,(fmt,48000,(fmt,)*3))
                self.assertEqual(m.run(HAL,1,48000),0)
                self.assertEqual(m.format_words(),(1,48000,(1,1,1)))
                self.assertEqual(m.mute_words(),(1,1,1))
                self.assertEqual(m.run(HAL,fmt,48000),0)
                self.assertEqual(m.format_words(),initial)
                self.assertEqual(m.mute_words(),(1,1,1))
            self.assertEqual(m.run(HAL,*g.baseline_format[:2]),0)
            self.assertEqual(g.recover("isolated HAL"),"quiesced")
            self.assertFalse(m.callback_count)
            self.assertTrue(all(x[0]==1 for x in m.arguments("earc_mute")))
        RESULT["separate_format_probe"]=dict(muted=True,rate=48000,format_request=1,
              input_states=["PCM","non-PCM"],emulated_flags=[1,1,1],
              part_of_device_guard=False,physical_transport_confirmed=False)


if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(DeviceCases)
    r=unittest.TextTestRunner(verbosity=2).run(suite)
    if not r.wasSuccessful():
        sys.exit(1)
    RESULT.update(groups=r.testsRun,deployable=False,receiver_tested=False,
        outcome_codes={0:"quiesced",10:"core candidate, quiesced",20:"declined",30:"unresolved"},
        scope="Two Linux AArch64 ELFs under emulated syscalls, saved C5 driver, simulated DSP and service")
    files=("core.c","core.h","output.c","output.h","policy.py","output.py","recovery.py",
           "transport.py","firmware.py","target.py","lg_audio.py","validate.py","validate_output.py",
           "build_device.py","device.h","device_io.c","device_watch.c","device_stop.c",
           "linux_lab.py","device_lab.py","validate_event5.py","dsp_status.py","local_process.py")
    RESULT["source_sha256_lf"]={p:sha256((HERE/p).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                                 for p in files}
    DEST.write_text(json.dumps(RESULT,indent=2)+"\n",encoding="utf-8")
    print("Saved",DEST.name,RESULT["runs"])
