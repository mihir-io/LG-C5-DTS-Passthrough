"""Unit tests for independent two-input cleanup. Never connects to a device."""
from copy import deepcopy
import unittest
from types import SimpleNamespace
from arc_limit import controls, probe_program, CORE, NORMAL, limited_profile, TRIPS
from arc_live import trial_program
from verify_arc import record


class TestLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=controls()
        cls.code=probe_program(cls.t).decode().split("\nlimit_probe()\n")[0]

    def setUp(self):
        d=self.d={}
        exec(self.code,d)
        s=deepcopy(self.t.base)
        self.links=links=list(d["LINKS"])
        self.calls=[]
        self.stock=s
        def request(action,service,payload):
            import json
            self.assertEqual((action,service),("updateEdid","eim"))
            values=json.loads(payload["values"])
            self.assertTrue(values["hpd_reset"])
            block=values["earc_audio"]
            p=int(payload["id"][-1])
            self.calls.append((p,block))
            links[p-1]=d["LINKS" if block==NORMAL else "CORE_LINKS"][p-1]
        d.update(luna_audio=lambda key:s["info" if key=="getARCEDIDInfo" else "state"],
                 audio_absent=lambda:True, db_digest=lambda:s["db"],profile=lambda:"TrueHD",
                 request_audio=request,edid_records=lambda:s["controls"],
                 edid_digest=lambda p:links[p-1],identity_services=lambda:s["services"],
                 cache_check=lambda:s["cache"],arc_outputs=lambda:s["sample"]["outputs"]+[s["sample"]["arc_fields"]],
                 signal=SimpleNamespace(SIGHUP=1,SIG_IGN=0,signal=lambda *args:None),
                 time=SimpleNamespace(sleep=lambda seconds:None),CLOCK=lambda:1,
                 select=SimpleNamespace(select=lambda *args:([],[],[])),
                 wait_stock=lambda:s)

    def test_interruption(self):
        d=self.d
        for p in (3,1):
            d["restrict_source"](p,d["LINKS"][p-1])
        self.assertEqual(self.links,d["CORE_LINKS"])
        r=d["probe_cleanup"](0)
        self.assertFalse(r["requested"])
        self.assertEqual(self.links,d["LINKS"])
        self.assertEqual(self.calls,[(3,CORE),(1,CORE),(3,NORMAL),(1,NORMAL)])

    def test_changed_link(self):
        d=self.d
        self.links[:]=d["CORE_LINKS"]
        self.links[2]="foreign"
        d["undo_limits"]({})
        self.assertEqual(self.calls,[(1,NORMAL)])
        self.assertEqual(self.links[2],"foreign")

    def test_non_source(self):
        d=self.d
        for p in (2,4):
            with self.assertRaises(ValueError):
                d["send_block"](p,CORE,d["LINKS"][p-1])
        with self.assertRaises(ValueError):
            d["send_block"](3,d["WIDE_AUDIO"],d["LINKS"][2])
        self.stock["state"]["arcActivation"]="eARC"
        with self.assertRaises(ValueError):
            d["send_block"](1,CORE,d["LINKS"][0])
        self.assertEqual(self.calls,[])

    def test_partial_apply(self):
        d=self.d
        self.links[2]=d["CORE_LINKS"][2]
        d["undo_limits"]({})
        self.assertEqual(self.calls,[(3,NORMAL)])
        self.assertEqual(self.links,d["LINKS"])


class TestActiveLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=controls("bounded-pcm","bounded-dd")

    def library(self,kind):
        text=trial_program(self.t,True,limited_profile(self.t,both=kind!="core"),
                           experiment=kind,switching=kind=="switch").decode()
        g={}
        exec(text.split("\narc_run(EarcSession(")[0],g)
        return g

    def test_owner(self):
        for kind in TRIPS:
            for fault in ("normal","lost-outgoing-reply","lost-return-reply"):
                with self.subTest(kind=kind,fault=fault):
                    ns=self.library(kind)
                    old=record("post-bounded-switch01")["tv"]["options"]
                    current=deepcopy(old)
                    k,normal,away=TRIPS[kind]
                    result={}
                    def change(action,payload):
                        self.assertEqual(action,"setSystemSettings")
                        (key,value),=payload["settings"].items()
                        current[key]=value
                        if key=="soundOutput":
                            current["prevSoundOutput"]=normal if value==away else away
                        if (fault=="lost-outgoing-reply" and value==away or
                                fault=="lost-return-reply" and value==normal):
                            raise ValueError("lost reply")
                        return {"returnValue":True}
                    ns.update(option_values=lambda:dict(current),sound_luna=change,
                              send_result=lambda fd,r:result.update(r),foreground=lambda:ns["LG3"],
                              CLOCK=lambda:0,time=SimpleNamespace(sleep=lambda seconds:None))
                    ns["trip_child"](1,old)
                    self.assertEqual(current,old)
                    self.assertEqual(bool(result["errors"]),fault=="lost-outgoing-reply")
                    with self.assertRaises(ValueError):ns["menu_write"]("other","on",old)

    def test_current_log(self):
        ns=self.library("switch")
        ns["AUDIT_START"]=11000000
        self.assertEqual(ns["session_lines"](b"[ 10.001000] old\n[ 11.001000] earc_route: new\n"),["new"])
        with self.assertRaises(ValueError):ns["session_lines"](b"[ 11.001000] earc_route: new\n")

    def test_partial_campaign(self):
        ns=self.library("core")
        links=[]
        ns.update(identity_services=lambda:self.t.base["services"],foreground=lambda:"com.webos.app.hdmi1",
                  edid_digest=lambda n:links[n-1],luna_audio=lambda _:self.t.base["state"],
                  time=SimpleNamespace(sleep=lambda _:None),wait_stock=lambda:None,
                  lg_app=lambda act,p:{"ok":True},arc_back=lambda:links.__setitem__(slice(None),ns["LINKS"]),
                  profile=lambda:"TrueHD",db_digest=lambda:self.t.base["db"],audio_absent=lambda:True)
        for count in range(3):
            links[:]=ns["WIDE_LINKS"]
            for port in [3,1][:count]:
                links[port-1]=ns["CORE_LINKS"][port-1]
            result={}
            ns["finish_limits"](result)
            self.assertTrue(result["restored"])
            self.assertEqual(links,ns["LINKS"])

    def test_late_mute(self):
        from arc_limit import acquisition_tail
        t=record("bounded-core01")["tv"]
        frames=deepcopy(t["frames"][8:])
        frames[1]["decoders"][0][2]="1"
        with self.assertRaises(ValueError):
            acquisition_tail(frames,0,frames[0]["begin"]-17424,t["owner"],self.t.plan.hashes[1])

    def test_priming_keeps_reference(self):
        from arc_limit import check_sources
        base=deepcopy(self.t.base)
        profile=limited_profile(self.t,both=True)
        self.assertEqual(self.t.base,base)
        self.assertNotEqual(profile["controls"]["data"][2],base["controls"]["data"][2])
        source=record("bounded-switch04")["fed_trial"]
        check_sources(self.t,source,True)
        source["onn"]=record("bounded-switch03")["tv"]["away"]["last"]["ports"][0]
        with self.assertRaises(ValueError):check_sources(self.t,source,True)

    def test_replay(self):
        from unittest.mock import patch
        from verify_bound import verify
        for tag in ("bounded-switch04","bounded-auto02","bounded-speaker02"):
            verify(tag)
            for fault in ("driver","edid","unloaded","clock","post","input"):
                run=record(tag)
                v=run["tv"]
                back=v["back"]
                post=record("post-"+tag)
                if fault=="driver":back["last"]["owner"]=0
                if fault=="edid":back["last"]["ports"][0]=self.t.base["ports"][0]
                if fault=="unloaded":v["driver"]["unloaded"]=False
                if fault=="clock":back["frames"][-2]["hdmi"][4]="0"
                if fault=="post":post["tv"]["db"]["configd_factory_db.json"]="changed"
                if fault=="input":
                    if run["switching"]:run["onn_away"][1]="different"
                    else:v["setting"]["final_menu"]["soundOutputDigital"]="auto"
                def replacement(name):
                    if name==tag:return run
                    if name=="post-"+tag:return post
                    return record(name)
                with self.subTest(tag=tag,fault=fault),patch("verify_bound.record",replacement):
                    with self.assertRaises(ValueError):verify(tag)

    def test_setting_return_needs_new_dts(self):
        from unittest.mock import patch
        from verify_bound import verify
        for tag in ("bounded-auto02","bounded-speaker02"):
            for fault in ("lost_event","stale_source","history","failed_close","return_mute"):
                run=record(tag)
                v=run["tv"]
                if fault=="lost_event":
                    last=[s for s in v["log"] if "hd status codec=5 " in s and s.endswith(": accepted")][-1]
                    v["log"].remove(last)
                if fault=="stale_source":run["resume_sources"]["onn"]=self.t.base["ports"][0]
                if fault=="history":v["setting"]["final_menu"]["prevSoundOutput"]="external_arc"
                if fault=="failed_close":run["fed_first"]["events"][-1][1][3]="open"
                if fault=="return_mute":
                    d=next(d for d in v["back"]["frames"][-1]["decoders"] if d[1]=="1")
                    d[2]="1"
                with self.subTest(tag=tag,fault=fault),patch("verify_bound.record",
                        side_effect=lambda name:run if name==tag else record(name)):
                    with self.assertRaises(ValueError):verify(tag)


if __name__=="__main__":unittest.main(verbosity=2)
