"""Local tests using private direct ARC captures. No device access."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from arc_live import controls, diagnostic_program, DIR, generated_profile, trial_program, validate_diagnostic
from arc_guard import arc_link
from arc_stock import source_program
from arc_supervisor import yamaha_probe
from verify_arc import check_advertising, check_direct


def report(tag):
    return json.loads((DIR/(tag+".json")).read_text())


def session(guarded=False):
    ns = {}
    script=trial_program(controls(),guarded).decode()
    exec(script.split("\narc_run(EarcSession(")[0],ns)
    return ns


class TestLiveArc(unittest.TestCase):
    def test_direct_capabilities(self):
        run=report("switch02")
        plans=check_advertising(run)
        for name,record in plans.items():
            self.assertEqual(record["observed"],"2c0957071507503d1ec05f7e07")
            self.assertEqual(record["simulated"],"290957071507503d04c0")
            self.assertEqual(record["source_readback"],name=="hdmi3")
        for fault in ("source","premature","restore","unrelated"):
            bad=deepcopy(run)
            tv=bad["tv"]
            if fault=="source":bad["fed_trial"]["edid"]=bad["fed_before"]["edid"]
            if fault=="premature":tv["last"]["ports"][0]=tv["away"]["last"]["ports"][0]
            if fault=="restore":tv["after"]["ports"][2]=tv["last"]["ports"][2]
            if fault=="unrelated":
                for k in ("away","back"):
                    tv[k]["last"]["ports"][0]=tv[k]["last"]["ports"][2]
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                check_advertising(bad)

    def test_input_return(self):
        run,post=report("switch02"),report("post-switch02")
        result=check_direct(run,post)["recovery"]
        self.assertEqual(result["source_samples"],32)
        self.assertEqual(result["away"]["codec"],"PCM")
        self.assertEqual(result["back"]["codec"],"DTS")
        self.assertEqual(result["back"]["callback_us"],381620)
        for fault in ("clock","pid","owner","stale","port","muted","driver"):
            bad=deepcopy(run)
            tv=bad["tv"]
            events=bad["fed"]["events"]
            back=tv["back"]
            if fault=="clock":events[5][1][4]=events[4][1][4]
            if fault=="pid":events[5][1][5]+=1
            if fault=="owner":back["last"]["owner"]=0
            if fault=="stale":
                # Leave initial acquisition intact, remove only the returning event.
                lines=[s for s in tv["log"] if "hd status codec=5 " in s and s.endswith(": accepted")]
                self.assertEqual(len(lines),2)
                tv["log"].remove(lines[-1])
            if fault=="port":back["last"]["ports"][3]=back["last"]["ports"][0]
            if fault=="muted":tv["away"]["frames"][2]["outputs"][2][2]="1"
            if fault=="driver":back["stats"]["hd_status_accepts"]=1
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                check_direct(bad,post)

    def test_channel_cues(self):
        from arc_channels import CHANNEL_PIN
        from arc_sync import clocked_source
        plan=controls().plan
        self.assertNotIn(CHANNEL_PIN.encode(),clocked_source(plan,channels=True))
        self.assertIn(CHANNEL_PIN.encode(),clocked_source(plan,audible=True,channels=True))
        run,post=report("channels01"),report("post-channels01")
        result=check_direct(run,post)
        self.assertEqual(result["cues"],6)
        self.assertEqual(result["steady_samples"],65)
        for fault in ("wrong_hash","lost_flash","late_flash","wrong_clip","silent"):
            bad=deepcopy(run)
            events=bad["fed"]["events"]
            if fault=="wrong_hash":events[0][1][-1]="other"
            if fault=="lost_flash":events[-2][1][5].pop()
            if fault=="late_flash":events[-2][1][5][0]=100
            if fault=="wrong_clip":bad["channels"]=False
            if fault=="silent":bad["audible"]=False
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                check_direct(bad,post)

    def test_attended_sync(self):
        from arc_sync import clocked_source, SYNC_PIN
        t=controls()
        self.assertNotIn(SYNC_PIN.encode(),clocked_source(t.plan))
        self.assertIn(SYNC_PIN.encode(),clocked_source(t.plan,audible=True))
        r,p=report("listen01"),report("post-listen01")
        self.assertEqual(check_direct(r,p)["cues"],8)
        for fault in ("wrong_hash","lost_flash","stale_position","silent"):
            bad=deepcopy(r)
            events=bad["fed"]["events"]
            if fault=="wrong_hash":events[0][1][-1]="other"
            if fault=="lost_flash":events[-2][1][5].pop()
            if fault=="stale_position":events[3][1][4]=events[2][1][4]
            if fault=="silent":bad["audible"]=False
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                check_direct(bad,p)

    def test_measured_output(self):
        run,post=report("core05"),report("post05")
        actual=check_direct(run,post)
        self.assertGreater(actual["steady_us"],12000000)
        self.assertEqual(actual["steady_samples"],64)
        for fault in ("stale","lost_format","underrun","missing_clock","muted","post"):
            x,y=deepcopy(run),deepcopy(post)
            tv=x["tv"]
            middle=tv["frames"][27]
            if fault=="stale":tv["log"]=[s for s in tv["log"] if "codec=5 output-type" not in s]
            if fault=="lost_format":tv["log"]=[s for s in tv["log"] if "Output Format : 1," not in s]
            if fault=="underrun":middle["arc_fields"]["Underflow"]="377"
            if fault=="missing_clock":middle["hdmi"][4]="0"
            if fault=="muted":middle["decoders"][0][2]="1"
            if fault=="post":y["tv"]["ports"][1]=y["tv"]["ports"][0]
            with self.subTest(fault=fault),self.assertRaises(ValueError):
                check_direct(x,y)

    def test_generated_session(self):
        t=controls()
        auto=generated_profile(t)
        program=trial_program(t,True,auto)
        self.assertNotIn(b"updateEdid",program)
        self.assertNotIn(b"setSystemSettings",program)
        source=source_program("DTS",t.plan,generated=True)
        self.assertIn(auto["links"][2].encode(),source)
        self.assertIn(b"CODEC='DTS'",source)
        with self.assertRaises(ValueError):
            source_program("DTS_HD",t.plan,generated=True)
        ns={}
        exec(program.decode().split("\narc_run(EarcSession(")[0],ns)
        actions=[]
        result={}
        current=[auto["links"][2]]
        def home():
            actions.append(1)
            current[0]=ns["LINKS"][2]
        def stop(code):
            raise SystemExit(code)
        ns.update(CLOCK=lambda:1,select=SimpleNamespace(select=lambda *args:([0],[],[])),
                  os=SimpleNamespace(read=lambda *args:b"R",_exit=stop),
                  send_result=lambda _,r:result.update(r),time=SimpleNamespace(sleep=lambda _:None),
                  foreground=lambda:"com.webos.app.hdmi1",identity_services=lambda:t.base["services"],
                  luna_audio=lambda action:t.base["state"],model_restore=lambda:actions.append("stock"),
                  profile=lambda:"TrueHD",db_digest=lambda:t.base["db"],audio_absent=lambda:True,
                  edid_digest=lambda p:{1:auto["hdmi1"],2:auto["links"][1],3:current[0]}[p],
                  lg_app=lambda op,port:actions.append(port) or {"ok":True},arc_back=home)
        with self.assertRaises(SystemExit):ns["cleanup_profile"](1,2)
        self.assertTrue(result["restored"])
        self.assertEqual(result["requests"],0)
        self.assertEqual(actions,["stock",3,1])

    def test_direct_controls(self):
        trial=controls()
        validate_diagnostic(trial,"audit03")
        d=report("audit03")
        s = d["tv"]["after"]
        rx = bytes.fromhex(d["receiver"])
        self.assertFalse(yamaha_probe(s,trial.plan,rx[:-1]))
        self.assertFalse(yamaha_probe(s,trial.plan,trial.plan.stock))
        with self.assertRaises(ValueError):
            controls().prepare(s,d["fed_after"],s["end"]+100)
        trial.prepare(s,d["fed_after"],s["end"]+100,probe_rx=rx)
        later=deepcopy(s)
        for span in (later,later['sample']):
            for k in ('begin','end'):
                span[k]+=4000000
        self.assertEqual(trial.announcement(later,later["end"]+100,None),
                         (3,{"earc_audio":"290957071507503d04c0","hpd_reset":True}))
        for key in ("arc_on","eARC","switch","ARC"):
            bad=deepcopy(s)
            if key=="arc_on":del bad["sample"]["arc_on"]
            if key=="eARC":bad["sample"]["outputs"][3][0]="On"
            if key=="switch":bad["sample"]["arc_on"]="0"
            if key=="ARC":bad["state"]["arcActivation"]="eARC"
            with self.assertRaises(ValueError):arc_link(bad,1)

    def test_diagnostic_isolated(self):
        self.assertNotIn(b"updateEdid",diagnostic_program(controls()))
        self.assertNotIn(b"setConfigs",trial_program(controls()))
        for guarded in (True,False):
            ns=session(guarded)
            snap=report("pcm03")["tv"]["after"]["sample"]
            self.assertTrue(ns["pcm_ok"]({"frame":snap}))
            snap["arc_on"]="0"
            with self.assertRaises(ValueError):ns["pcm_ok"]({"frame":snap})

    def test_independent_restore(self):
        for guarded in (True,False):
            for mode in ("lost_pipe","normal","foreign","automatic"):
                with self.subTest(guarded=guarded,mode=mode):
                    ns=session(guarded)
                    requests=[]
                    result={}
                    link=[{"foreign":"other","automatic":ns["LINKS"][2]}.get(mode,ns["TARGET"])]
                    def update(port,value,reset):
                        requests.append((port,value,reset))
                        link[0]=ns["LINKS"][2]
                    def exitcode(code):
                        raise SystemExit(code)
                    ns.update(service_update=update, CLOCK=lambda:200, audio_absent=lambda:True,
                              profile=lambda:"TrueHD",db_digest=lambda:ns["BASELINE"]["db"],
                              edid_records=lambda:ns["BASELINE"]["controls"],
                              identity_services=lambda:ns["BASELINE"]["services"],
                              arc_back=lambda:requests.append("home"),
                              model_restore=lambda:requests.append("model"),
                              edid_digest=lambda port:link[0],select=SimpleNamespace(select=lambda *a:([0],[],[])),
                              time=SimpleNamespace(sleep=lambda _:None),send_result=lambda _,r:result.update(r),
                              os=SimpleNamespace(read=lambda *args:b"" if mode=="lost_pipe" else b"R",_exit=exitcode))
                    with self.assertRaises(SystemExit):ns["cleanup_profile"](1,2)
                    self.assertEqual(result["restored"],mode!="foreign")
                    expected=["home"] if mode=="lost_pipe" else []
                    if guarded:expected.append("model")
                    if mode in ("lost_pipe","normal"):expected.append((3,"26095707150750",True))
                    self.assertEqual(requests,expected)


if __name__=="__main__":
    unittest.main(verbosity=2)
