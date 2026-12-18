"""Offline only. Verify the read-only evidence and the proposed PCM pulse.

Run from the C5 working directory with the existing local emulator dependencies.
Neither the SSH client nor the system mixer is invoked by this suite.
"""
from copy import deepcopy
from hashlib import sha256
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from audio_port import GET_MUTE, HAL_HOLD, REAPPLY, SINK
from driver_transport import BusDriver
from firmware import HERE, load
from lg_audio import ROUTER
import pcm_bundle
import pcm_locks
import pcm_observe as obs
import pcm_trial as pulse
import pcm_window as monitor

RESULT = {}
READS = json.loads((HERE / "c5-live-reads.json").read_text())
STATUS = json.loads((HERE / "c5-pcm-readback.json").read_text())
BASE = STATUS["pcm"]["samples"][-1]


class Evidence(unittest.TestCase):
    def test_property_readers(self):
        data = READS["property_lock"]
        self.assertEqual(data["build"], obs.BUILD)
        self.assertEqual(data["timeout_parameter"], 5)
        for key in ("hdmi", "adec", "arc_mute", "earc"):
            self.assertEqual(data["before"][key], data["after"][key])
        prop, status = [], []
        for first, second, begin, opened, read, closing, closed in data["pairs"]:
            self.assertTrue(begin < closing <= closed and begin <= opened <= read)
            if second in ("output", "hdmi"):
                self.assertGreaterEqual(opened, closed)
                prop.append(opened-begin)
            else:
                self.assertIn(second, ("sndout", "adec"))
                self.assertLess(read, closing)
                status.append(read-begin)
        self.assertEqual((len(prop), len(status)), (6, 6))
        RESULT["paired_reads"] = dict(property_open_after_close_us=prop,
                                      other_status_finished_while_open_us=status)

    def test_sndout_pairs(self):
        data = READS["concurrent_status"]
        overlaps = [min(b, d) - max(a, c) for a, b, c, d in data["us"]]
        labels = [sum(pair == ["send_command_sync"]*2 for pair in trials)
                  for trials in data["labels"]]
        self.assertEqual(len(overlaps), 10)
        self.assertTrue(all(t > 0 for t in overlaps))
        self.assertEqual(sum(n > 0 for n in labels), 6)
        self.assertEqual(data["underflow_before"], data["underflow_after"])
        RESULT["status_pairs"] = dict(overlap_us=overlaps, sequential_wait_pairs=labels)

    def test_actual_states(self):
        self.assertEqual(STATUS["pcm"]["build"], obs.BUILD)
        for r in STATUS["pcm"]["samples"]:
            monitor.compare(BASE, r, 0)
        idle = STATUS["stopped"]
        self.assertEqual(BASE["controller"], "outctrlbin_032e0002")
        self.assertEqual(idle["mixer"], BASE["mixer"])
        self.assertNotEqual(idle["fmt"], BASE["pcm"])
        with patch.object(obs, "lines", return_value=idle["hdmi"]):
            with self.assertRaisesRegex(ValueError, "AudioData"):
                obs.route()
        timing = STATUS["timing"]
        monitor.compare(timing["baseline"], timing["final"], 0)
        normal, late = timing["runs"]
        self.assertEqual(len(normal["observer"]["rows"]), 3)
        self.assertEqual(late["observer"]["error"], "observer deadline")
        self.assertLess(monitor.WINDOW_US, late["check_finished_us"])
        self.assertLess(late["check_finished_us"], late["local_sleep_us"])
        RESULT["idle_timing"] = dict(complete_check_us=late["check_finished_us"],
            diagnostic_sleep_us=late["local_sleep_us"], pcm_refused=timing["pcm_decline"])

    def test_stream_separation(self):
        self.assertEqual(pcm_bundle.bundle(), pcm_bundle.bundle("preview"))
        for mode in ("preview", "idle", "pulse"):
            program = pcm_bundle.bundle(mode)
            self.assertEqual("cset" in program, mode == "pulse")
            self.assertNotIn("shell=True", program)
            self.assertNotIn("ssh ", program)
            self.assertNotIn("adb ", program)
            self.assertNotIn("socket.", program)
        with self.assertRaises(ValueError):
            pulse.authorized_pcm([])
        with self.assertRaises(ValueError):
            pcm_bundle.bundle("test")
        with patch.object(pulse.subprocess, "run", side_effect=AssertionError):
            for bad in (-1, True, "1", 2, 32):
                with self.assertRaises(ValueError):
                    pulse.mixer_request(bad)

    def test_strict_parsing(self):
        for bad in ([], ["Mute=0", "Mute=0"], ["Mute="], ["Mute"]):
            with self.assertRaises(ValueError):
                obs.fields(bad, ("Mute",))
        raw = ("numid=81,iface=MIXER,name='Mute Output'\n"
               "  ; type=INTEGER,access=rw------,values=14,min=0,max=16777215,step=0\n"
               "  : values=" + ",".join(map(str, BASE["mixer"])) + "\n")
        for old, new in [("Mute", "Other"), ("=81", "=82"), ("=14", "=13"),
                         ("0,1", "2,1"), ("0,1", "1")]:
            with patch.object(obs.subprocess, "check_output", return_value=raw.replace(old,new).encode()):
                with self.assertRaises(ValueError):
                    obs.cget(81)
        with patch.object(obs.subprocess, "check_output", return_value=raw.encode()):
            self.assertEqual(obs.cget(81), BASE["mixer"])

    def test_fresh_guard(self):
        route = {k: BASE[k] for k in monitor.FIELDS}
        for fault in ("none", "input", "end", "earc", "format", "other"):
            alt = dict(route, graph="changed")
            readings = [alt if fault == "input" else route, alt if fault == "end" else route]
            states = list(BASE["mixer"])
            if fault == "other":
                states[0] ^= 1
            ctl = {81:states, 91:[int(fault != "earc")], 92:obs.PCM if fault != "format" else [2,1,0,0,1]}
            with patch.object(monitor, "CLOCK", side_effect=[0, 11000]), \
                 patch.object(monitor, "route", side_effect=readings), \
                 patch.object(monitor, "cget", side_effect=ctl.__getitem__):
                if fault == "none":
                    self.assertEqual(monitor.check_owner(BASE), dict(bit=0, duration_us=11000))
                else:
                    with self.assertRaises(ValueError):
                        monitor.check_owner(BASE)


class Rehearsal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image, mod = load()
        cls.m = BusDriver(image)
        cls.ctl = int(BASE["controller"].split("_")[-1], 16)
        RESULT["image"] = pcm_locks.audit(image, mod)

    def initialise(self):
        self.m.reset(index=1, connected=False)
        self.m.w(SINK+0x30, self.ctl)
        self.m.seed(self.ctl, {"mute-output":0, "mute-input":0})
        for n, value in enumerate(BASE["mixer"]):
            self.m.w(ROUTER+0xe8+12*n, value)

    def sample(self):
        r = deepcopy(BASE)
        r["mixer"] = list(self.m.get(GET_MUTE, 14))
        r["arc_cache"] = self.m.r(ROUTER+0x124)
        status, bit = self.m.query(self.ctl, "mute-output")
        self.assertEqual(status, 0)
        r["controller_mute"] = bit
        return r

    def test_physical_counterexample(self):
        self.initialise()
        self.assertEqual(self.m.mute_output(32, 1), 0)
        self.assertEqual(self.m.stores, [])
        self.m.run(HAL_HOLD, 1)
        before = list(self.m.peripheral)
        self.assertEqual(before, [1, 1])
        monitor.compare(BASE, self.sample(), 1)
        self.m.run(REAPPLY, SINK)
        after = list(self.m.peripheral)
        self.assertEqual(after, [0, 0])
        monitor.compare(BASE, self.sample(), 1)
        RESULT["reapply"] = dict(software_flags=obs.observed(self.sample()),
            modeled_hardware_before=before, modeled_hardware_after=after, live_hardware=False)

    def test_rejected_set(self):
        self.initialise()
        self.m.reject.add((self.ctl,"mute-output"))
        rc = self.m.mute_output(32, 1)
        r = self.sample()
        self.assertEqual((rc, obs.observed(r)), (0, (1, 1, 0)))
        with self.assertRaises(ValueError):
            monitor.compare(BASE, r, 1)
        RESULT["rejection"] = dict(driver_rc=rc, software_flags=obs.observed(r))

    def run_fault(self, fault):
        self.initialise()
        usec = 0
        checks = []
        writes = []

        def wait(seconds):
            nonlocal usec
            usec += int(round(seconds * 1e6))

        def baseline():
            data = deepcopy(STATUS["pcm"])
            if fault == "pre-muted":
                for row in data["samples"]:
                    row["mixer"][5] = row["arc_cache"] = row["controller_mute"] = 1
            if fault == "slow":
                data["samples"][0]["duration_us"] = 170000
            if fault == "idle":
                raise ValueError("stopped input")
            return data

        def owner(base):
            checks.append(True)
            if (fault == "changed" and len(checks) == 2) or (fault == "replaced" and len(checks) == 1):
                raise ValueError("replacement")
            if fault == "busy" and len(checks) == 2:
                raise TimeoutError("blocked mixer check")
            wait(.025)
            return dict(bit=self.m.get(GET_MUTE,14)[5], duration_us=25000)

        def pretend_command(cmd, **kw):
            self.assertEqual(cmd[:6], ["/usr/bin/amixer", "-q", "-c", "0", "cset", "numid=81"])
            self.assertEqual(len(cmd), 7)
            self.assertEqual(kw["timeout"], .25)
            self.assertTrue(kw["check"])
            args = list(map(int, cmd[6].split(",")))
            bit = int(not writes)
            self.assertEqual(args, [32, bit]+[0]*12)
            writes.append(bit)
            wait(.012)
            if fault == "failed restore" and bit == 0:
                raise TimeoutError("restore")
            if fault == "no change" and bit == 1:
                raise OSError("no write")
            self.m.reject.clear()
            if fault == "lost hold" and bit or fault == "lost restore" and not bit:
                self.m.reject.add((self.ctl,"mute-output"))
            self.assertEqual(self.m.mute_output(*args[:2]), 0)
            self.assertEqual(self.m.sent[-1], (self.ctl, r"mute-output=%d\mute-input=%d" % (bit,bit)))
            self.assertEqual(self.m.stores, [])
            if fault == "partial" and bit:
                raise TimeoutError("ambiguous return")

        def observe(base, bit):
            if fault == "interrupted":
                raise KeyboardInterrupt()
            if fault == "late":
                wait(.4)
                return dict(error="observer deadline", elapsed_us=400010)
            if fault == "expired":
                wait(1.3)
                return dict(error="long delay", elapsed_us=1300000)
            def read():
                wait(.032)
                row = self.sample()
                if fault == "underflow":
                    row["underflow"] += 1
                if fault == "transient":
                    row["graph"] = "changed"
                return row
            start = usec
            result = monitor.watch(base, bit, start, 0, read)
            result["elapsed_us"] = usec-start
            return result

        def final():
            row = self.sample()
            if fault == "after":
                row["graph"] = "other"
            return row

        fake = SimpleNamespace(sleep=wait)
        with patch.multiple(pulse, CLOCK=lambda:usec, time=fake, preview=baseline,
                            check_owner=owner, snapshot=final, window=observe), \
             patch.multiple(monitor, CLOCK=lambda:usec, time=fake), \
             patch.object(pulse.subprocess, "run", side_effect=pretend_command):
            result = pulse.exercise()
        self.assertEqual(writes, result["attempted"])
        self.assertFalse(result["physical_silence_verified"])
        return dict(outcome=result["outcome"], attempted=writes, held=result["software_hold"],
                    back=result["baseline_back"], errors=result["errors"])

    def test_trial_matrix(self):
        cases = {"software pulse verified":["ok"], "declined":["pre-muted","slow","replaced","idle"],
                 "interrupted":["lost hold","partial","late","interrupted","no change","underflow"],
                 "unresolved":["lost restore","failed restore","busy","changed","expired","transient","after"]}
        results = {}
        for expected, faults in cases.items():
            for fault in faults:
                with self.subTest(fault=fault):
                    r = self.run_fault(fault)
                    self.assertEqual(r["outcome"], expected, r)
                    self.assertEqual(r["back"], expected in ("software pulse verified", "interrupted"))
                    if expected == "declined":
                        self.assertEqual(r["attempted"], [])
                    elif fault in ("busy","expired","changed","transient","no change"):
                        self.assertEqual(r["attempted"], [1])
                    else:
                        self.assertEqual(r["attempted"], [1,0])
                    results[fault] = r
        RESULT["pulse_scenarios"] = results


if __name__ == "__main__":
    tests = unittest.defaultTestLoader.loadTestsFromModule(__import__("__main__"))
    passed = unittest.TextTestRunner(verbosity=2).run(tests)
    if not passed.wasSuccessful():
        raise SystemExit(1)
    RESULT["wait_replays"] = pcm_locks.replay_waits()
    RESULT["groups"] = passed.testsRun
    RESULT["scope"] = "Recorded C5 reads and offline stock driver replay. No live writes or audio."
    files = [*HERE.glob("pcm_*.py"), HERE/"c5-pcm-readback.json", HERE/"c5-live-reads.json",
             HERE/"validate_pcm.py", HERE/"timeout_lab.py", HERE/"driver_transport.py"]
    RESULT["sha256_lf"] = {p.name:sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                           for p in sorted(files)}
    output = HERE/"build"/"pcm-validation.json"
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(RESULT, indent=2)+"\n", encoding="utf-8")
    print("Passed", len(RESULT["pulse_scenarios"]), "rehearsals and",
          len(RESULT["wait_replays"]), "timeout replays. Saved", output.name)
