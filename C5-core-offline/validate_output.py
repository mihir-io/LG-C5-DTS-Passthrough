"""Run the original C5 suite and the offline output and recovery regression cases."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import re
import sys
from threading import Barrier
import unittest

DEST = Path(__file__).resolve().parent/"build/output-validation.json"
if __name__=="__main__" and DEST.is_file():
    DEST.unlink()

import validate as base  # Enables the checked local Python package cache.
from firmware import HERE, load, sha256
from target import captured, verify, OUTPUT_FLOW
from lg_audio import INPUT, DEC, OUT, GATE
from output import BANKS, CTX, CFG, OutputC5, OutputPolicy, Finding, Disposition, payload
from policy import CLOSED, FLAGS, IDLE
from recovery import Guard, Identity
from monitor import exercise

RESULT = {}
REF = json.loads(captured("C5-33.31.69-evidence.json"))
SINK_ID = int(REF["live_HDMI1_snapshot"]["eARC_DSP_output"].split("/")[-1],16)


class OutputCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image, module = load()
        RESULT["target"] = verify(image,module)
        cls.p = OutputPolicy(base.compile_policy(output_status=True))
        RESULT["build"] = base.RESULTS["build"]
        cls.m = OutputC5(image)

    def setUp(self):
        self.p.reset()
        self.m.reset(connected=False)

    def fresh(self, index=1, *, arm=True, progress=True, epoch=37):
        m = self.m
        self.p.reset()
        m.reset(index=index,connected=False)
        o = Identity(epoch,index,m.r(INPUT+0x44),m.decoder_reply,SINK_ID)
        guard = Guard(m,self.p,base.CORE,owner=o,fallback=base.FALLBACK)
        if arm:
            guard.arm(100)
            if progress:
                self.assertEqual(guard.progress(200,4096,8192,4),"active")
        return guard

    def envelope(self, guard, **updates):
        o = guard.owner
        event = dict(output=3,epoch=o.epoch,adec=o.adec,uid=o.hdmi,decoder_uid=o.decoder,
                     sink=o.sink,flags=FLAGS,sequence=1,observed_ms=220,now=230)
        event.update(updates)
        return event

    def stopped(self, g):
        m = self.m
        self.assertEqual(g.state,"quiesced",g.journal)
        self.assertEqual(g.p.state["phase"],CLOSED)
        self.assertTrue(g.tx.closed and not g.tx.dirty)
        self.assertEqual(g.model.values,g.snapshot)
        self.assertEqual(g.model.values["start"],0)
        self.assertEqual((m.ingress,m.edges),({"input"},set()))
        self.assertEqual(m.r(m.adec+10,1),0)
        self.assertEqual(m.run(GATE),0)
        self.assertEqual(m.callback_count,0)
        self.assertFalse(m.arguments("earc_format"))
        self.assertTrue(m.arguments("earc_mute"))
        self.assertTrue(all(a[0]==1 for a in m.arguments("earc_mute")))
        self.assertEqual(m.mute_words(),(1,1,1))
        self.assertEqual(m.format_words(),g.baseline_format)

    def test_01_saved_output_controls(self):
        m=self.m
        m.policy=self.p
        self.assertEqual(SINK_ID,0x03240003)
        self.assertEqual({row["earc_alsa92"] for row in base.ROWS if row["hdmi_codec"]=="DTS"},
                         {",".join(map(str,base.FALLBACK))})
        names = RESULT["target"]["status_labels"]
        records = []
        for line in base.TRACE["control"]["kernelAudio"]:
            capture = re.search(r"_cb_output_status .* ARC (\w+) (\d+) ch (\d+) acmod (\d+) Hz",line)
            if not capture:
                continue
            name, channels, mode, hz=capture.groups()
            report,seen=m.dispatch(payload(names.index(name),int(channels),int(hz),int(mode)))
            self.assertEqual(report["disposition"],Disposition.FORWARD_CONTROL)
            records.append([name,seen.control_result(len(records)+1)])
        self.assertEqual(records,[["ac3","non-PCM request"],["pcm","PCM request"]])
        self.assertEqual(self.p.state["phase"],IDLE)
        RESULT["recorded_control_replay"] = records
        RESULT["additional_audio_instructions"] = len(OUTPUT_FLOW)

    def test_02_repeated_and_changed_events(self):
        m = self.m
        m.policy = self.p
        cases = []
        for kind in range(5):
            raw=payload(kind)
            _, obs = m.dispatch(raw)
            expected="non-PCM request" if kind else "PCM request"
            self.assertEqual(obs.control_result(obs.number),expected)
            self.assertEqual([c[0] for c in obs.calls],["earc_mute","earc_channels","earc_format",
                                                       "earc_mute","earc_finish"])
            cases.append([kind,obs.hal_format,obs.hal_rate,list(obs.channel_status)])
            _, duplicate=m.dispatch(raw)
            self.assertEqual(duplicate.calls,(("earc_finish",0),))
            self.assertEqual(duplicate.before,duplicate.after)
            self.assertEqual(duplicate.control_result(duplicate.number),"unconfirmed")
            self.assertEqual(obs.control_result(duplicate.number),"unconfirmed")
        _, high=m.dispatch(payload(2,hz=192000))
        self.assertEqual(high.control_result(high.number),"non-PCM request")
        _, pcm=m.dispatch(payload(0,acmod=6))
        _, changed=m.dispatch(payload(1,acmod=2))
        self.assertEqual((pcm.cached[3],changed.cached[3],changed.event[3]),(6,6,2))
        self.assertIn(("earc_channels",2,6),changed.calls)
        for mutation in (dict(after=changed.before),dict(hal_rate=44100),dict(hal_format=0),
                         dict(channel_status=(1,0,1)), dict(mute=(0,1,0)),dict(calls=())):
            altered=replace(changed,**mutation)
            self.assertEqual(altered.control_result(changed.number),"unconfirmed")
        RESULT["stock_emulation"]=dict(format_rate_and_three_indicators=cases,
            duplicate_new_format_calls=0,high_rate_control_hz=high.hal_rate,
            changed_acmod=[changed.event[3],changed.cached[3]],
            order=[list(c) for c in changed.calls],physical_readback=False)

    def test_03_status_bounds(self):
        m=self.m
        m.policy=self.p
        blocked=list(range(5,256))+[256,65535,0x80000000,0xffffffff]
        for code in blocked:
            report,value=m.dispatch(payload(code))
            self.assertEqual(report["disposition"],Disposition.DISCARD)
            self.assertEqual(report["format"],code)
            self.assertIsNone(value)
        for n in (*range(16),17,32,4096):
            report,value=m.dispatch(bytes(n))
            self.assertEqual(report["finding"],Finding.BAD_LENGTH)
            self.assertFalse(report["captured"])
        for raw in (payload(1,channels=0),payload(2,hz=0),payload(3,acmod=256)):
            self.assertEqual(m.dispatch(raw)[0]["finding"],Finding.BAD_TRANSPORT)
        self.assertEqual(m.callback_count,0)
        self.assertFalse(m.calls)
        RESULT["input_validation"]=dict(unassigned_or_unknown=len(blocked),bad_lengths=19,
                                      stock_dispatches_for_bad_inputs=0)

    def test_04_active_numeric_capture_and_abort(self):
        count=0
        for index in (0,1):
            for event in (*range(9),11,48,202,0xffffffff):
                g=self.fresh(index)
                envelope=self.envelope(g)
                report=g.output(payload(event),**envelope)
                reason=(Finding.PCM_FALLBACK if event==0 else Finding.DIFFERENT_CODEC if event<5
                        else Finding.DTS_CORE_CANDIDATE if event==5 else Finding.UNTYPED)
                self.assertEqual((report["finding"],report["format"]),(reason,event))
                self.assertEqual(report["disposition"],Disposition.ABORT_AND_RESTORE)
                self.assertEqual([report[k] for k in ("captured","channels","hz","acmod")],
                                 [1,2,48000,2])
                self.stopped(g)
                writes=g.model.log[:]
                late=g.output(payload(1),**envelope)
                self.assertEqual(late["finding"],Finding.LATE)
                self.assertEqual(writes,g.model.log)
                self.assertEqual(self.m.callback_count,0)
                count+=1
        RESULT["guarded_status"]=dict(cases=count,raw_numeric_only=True,stock_dispatches=0,
                                   unmute_requests=0,verified_DTS_event=None)

    def test_05_freshness_and_identity(self):
        bad = [
            *( (dict(flags=FLAGS^(1<<n)),Finding.LOST_GUARDS) for n in range(14) ),
            *( (dict([(key,value)]),Finding.WRONG_SESSION) for key,value in
               (("epoch",8),("uid",13),("decoder_uid",0),("adec",0),("sink",123)) ),
            *( (change,Finding.STALE) for change in
               (dict(observed_ms=199),dict(observed_ms=231),dict(now=471),
                dict(now=199),dict(sequence=0),dict(observed_ms=1800,now=1800)) )]
        for change,reason in bad:
            g=self.fresh()
            r=g.output(payload(7),**self.envelope(g,**change))
            self.assertEqual(r["finding"],reason,change)
            self.assertFalse(r["captured"])
            self.stopped(g)
        for raw,reason in ((b"",Finding.BAD_LENGTH),(payload(6)+b"x",Finding.BAD_LENGTH),
                           (payload(6,8,192000),Finding.BAD_TRANSPORT),
                           (payload(6,hz=44100),Finding.BAD_TRANSPORT)):
            g=self.fresh()
            r=g.output(raw,**self.envelope(g))
            self.assertEqual(r["finding"],reason)
            self.stopped(g)
        g=self.fresh(progress=False)
        r=g.output(payload(7),**self.envelope(g))
        self.assertEqual(r["finding"],Finding.NO_PROGRESS)
        self.stopped(g)
        g=self.fresh()
        g.output_sequence=4
        r=g.output(payload(6),**self.envelope(g,sequence=4))
        self.assertEqual(r["finding"],Finding.STALE)
        self.stopped(g)
        g=self.fresh()
        r=g.output(payload(7),**self.envelope(g,output=2))
        self.assertEqual(r["disposition"],Disposition.UNRELATED)
        self.assertEqual(g.state,"active")
        self.assertEqual(g.poll(1700),"active")
        self.assertEqual(g.poll(1701),"quiesced")
        self.assertEqual(g.reason,"no-progress")
        self.stopped(g)
        RESULT["context_rejections"]=len(bad)+6

    def test_06_guard_fault_matrix(self):
        for fault in ("write","readback"):
            for n in range(14):
                g=self.fresh(arm=False)
                if n<6:
                    with self.assertRaises(OSError):
                        g.arm(0,fault=(fault,n))
                    self.assertEqual(g.reason,"arm-error")
                else:
                    g.arm(0,fault=(fault,n))
                    self.assertEqual(g.recover("fault"),"unresolved")
                    self.assertEqual(len(g.model.log),n+1)
                    self.assertTrue(g.tx.dirty)
                    self.assertTrue(self.m.edges)
                    self.assertEqual(g.recover("timer"),"unresolved")
                    self.assertEqual(len(g.model.log),n+1)
                    g.model.fault=()
                    g.recover("operator",retry=True)
                self.stopped(g)
        RESULT["journal_faults"]=dict(prepare=12,cleanup=16,explicit_retry_needed=16)

    def test_07_ownership_fence(self):
        for problem in ("epoch","sink","uid","decoder","connection","mask","mute","receiver",
                        "renderer","model-owner"):
            g=self.fresh()
            m=self.m
            if problem=="epoch": g.source_epoch+=1
            if problem=="sink": g.sink+=1
            if problem=="uid": m.w(INPUT+0x44,99)
            if problem=="decoder": m.w(DEC+0x24,99)
            if problem=="connection": m.w(m.adec+12,7)
            if problem=="mask": m.w(OUT+0x14,16)
            if problem=="mute": g.model.renderer_muted=False
            if problem=="receiver": g.receiver_muted=False
            if problem=="renderer": g.renderer_muted=False
            if problem=="model-owner": g.model.owner=(1,1,1,1)
            before=(g.model.log[:],m.calls[:])
            self.assertEqual(g.poll(201),"unresolved",problem)
            self.assertEqual(g.recover("again",retry=True),"unresolved")
            self.assertEqual((g.model.log,m.calls),before)
            self.assertEqual(self.p.state["phase"],CLOSED)
            self.assertEqual(m.mute_words(),(1,1,1))
            self.assertTrue(g.tx.dirty)
        RESULT["ownership_or_mute_loss"]=dict(blocked=10,recovery_claimed=0,
                                               subsequent_writes=0)

    def test_08_independent_health_checks(self):
        for problem in ("disconnect","input","dsp","graph","mute-word","format","clock"):
            g=self.fresh()
            m=self.m
            if problem=="disconnect": m.edges.remove("renderer")
            if problem=="input": m.hdmi=1
            if problem=="dsp": g.model.values["start"]=0
            if problem=="graph": g.model.graph=0
            if problem=="mute-word": m.w(BANKS[24]+0x20,0)
            if problem=="format": m.w(BANKS[40],2)
            if problem=="clock": self.assertEqual(g.poll(250),"active")
            g.poll(230)
            if problem=="format":
                self.assertEqual(g.reason,"format-drift")
                self.assertEqual(g.state,"unresolved")
                self.assertFalse(m.edges)
                self.assertEqual(g.model.values,g.snapshot)
                self.assertEqual(m.mute_words(),(1,1,1))
                self.assertEqual(m.r(BANKS[40]),2)  # Never overwrite an unexplained change.
            else:
                self.stopped(g)
        # A previously set non-PCM bit has zero evidentiary value.
        g=self.fresh(arm=False)
        for pos in (CTX+0x38,BANKS[24]+0x10,BANKS[40]): self.m.w(pos,2)
        self.m.w(CTX+0x44,1)
        self.m.w(CFG+0x68,48000)
        g.arm(100)
        g.progress(200,4096,100,1)
        g.output(payload(7),**self.envelope(g))
        self.assertEqual(g.reason,"status-untyped")
        self.stopped(g)
        RESULT["drift"]=dict(mute_reasserted=True,format_mismatch="unresolved",
                             cached_bit_accepted_as_confirmation=False)

    def test_09_concurrent_stop(self):
        for i in range(6):
            g=self.fresh(index=i%2)
            barrier=Barrier(4,timeout=3)
            def compete(fn):
                barrier.wait()
                fn()
            with ThreadPoolExecutor(max_workers=4) as threads:
                futures=[threads.submit(compete,fn) for fn in (
                    lambda:g.recover("requested"),lambda:g.recover("exit"),
                    lambda:g.poll(1701),lambda:g.output(payload(6),**self.envelope(g)))]
                for future in futures:
                    future.result(timeout=4)
            self.stopped(g)
            self.assertEqual(g.journal.count("fenced"),1)
            self.assertEqual(g.journal.count("quiesced"),1)
            self.assertEqual(len(g.model.log),14)
            self.assertEqual(g.model.log[6:8],[("drop",1),("start",0)])
            with self.assertRaises(ValueError):
                g.arm(0)
        RESULT["simultaneous_stop"]=dict(rounds=6,contenders_per_round=4,duplicate_rollbacks=0)

    def test_10_incomplete_disconnect(self):
        for link in ("mixer","renderer","decoder"):
            g=self.fresh()
            self.m.stuck_disconnect=link
            self.assertEqual(g.recover("stop"),"unresolved")
            self.assertIn(link,self.m.ingress | self.m.edges)
            self.assertEqual(g.tx.original,g.model.values)
            self.assertFalse(g.tx.dirty)
            before=(self.m.calls[:],g.model.log[:])
            self.assertEqual(g.recover("timeout"),"unresolved")
            self.assertEqual(g.output(payload(0),**self.envelope(g))["finding"],Finding.LATE)
            self.assertEqual((self.m.calls,g.model.log),before)
            self.assertEqual(self.m.mute_words(),(1,1,1))
        RESULT["incomplete_disconnect"]=dict(unresolved=3,success_claims=0)

    def test_11_late_and_malformed_reports(self):
        g=self.fresh()
        g.recover("done")
        self.stopped(g)
        # The second interlock must work even if the decision CPU resets.
        self.p.reset()
        self.assertEqual(g.output(payload(1),**self.envelope(g))["finding"],Finding.LATE)
        self.assertEqual(self.m.callback_count,0)
        self.assertEqual(self.m.mute_words(),(1,1,1))
        for change in (dict(sequence=-1),dict(sequence=1<<32),dict(uid=None)):
            g=self.fresh()
            with self.assertRaisesRegex(ValueError,"invalid status envelope"):
                g.output(payload(1),**self.envelope(g,**change))
            self.assertEqual(g.reason,"status-error")
            self.stopped(g)
        for problem in ("receiver","late-clock","epoch","route"):
            g=self.fresh(arm=False)
            if problem=="receiver": g.receiver_muted=False
            if problem=="epoch": g.source_epoch+=1
            if problem=="route": self.m.w(OUT+0x14,16)
            with self.assertRaises(ValueError):
                g.arm(0xffffffff if problem=="late-clock" else 0)
            self.assertEqual(g.state,"new")
            self.assertFalse(self.m.arguments("earc_mute"))
            self.assertFalse(self.m.props)
        RESULT["preconditions"]=dict(preflight_declines=4,invalid_envelopes=3,
                                      post_reset_stock_dispatches=0)

    def test_12_independent_process(self):
        results={}
        for scenario,reason in (("stop","requested"),("exit","controller-exit"),
                                ("partial","no-progress"),("duplicate","invalid-message"),
                                ("old","invalid-message"),("deadline","deadline")):
            g=self.fresh(arm=False)
            sample=exercise(g,scenario)
            self.assertEqual(sample["reason"],reason)
            self.assertEqual(sample["controller_alive_at_recovery"],scenario!="exit")
            self.assertGreaterEqual(sample["messages"],1)
            if scenario=="partial":
                self.assertGreaterEqual(sample["elapsed_ms"],1501)
            if scenario=="deadline":
                self.assertGreaterEqual(sample["elapsed_ms"],8000)
                self.assertGreater(sample["messages"],5)
            self.stopped(g)
            results[scenario]=sample
        RESULT["controller_process"]=results


if __name__=="__main__":
    loader = unittest.defaultTestLoader
    prior = loader.loadTestsFromTestCase(base.Cases)
    current = loader.loadTestsFromTestCase(OutputCases)
    RESULT["original_groups"] = prior.countTestCases()
    RESULT["output_and_recovery_groups"] = current.countTestCases()
    suite = unittest.TestSuite((prior,current))
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    if not outcome.wasSuccessful():
        sys.exit(1)
    RESULT.update(tests_passed=outcome.testsRun, deployable=False, hardware_verified=False,
                  scope="Offline C5 instruction replay and separate PC playback process with simulated I/O")
    files=("core.c","core.h","firmware.py","lg_audio.py","policy.py","target.py",
           "transport.py","validate.py","requirements.txt","output.c","output.h","output.py",
           "recovery.py","monitor.py","controller_fixture.py","validate_output.py")
    RESULT["source_sha256_lf"]={name:sha256((HERE/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                                for name in files}
    DEST.write_text(json.dumps(RESULT,indent=2)+"\n",encoding="utf-8")
    print("Saved",DEST.name)
