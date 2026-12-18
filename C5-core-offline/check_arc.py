"""Offline tests for direct ARC. Fixture ARC states are synthetic, even when
using timing, EDID, decoder and callback examples from recorded eARC sessions.
"""
from copy import deepcopy
import json
import io
from types import SimpleNamespace
import unittest

from arc_edid import BUILTIN, BUILTIN_DTS, CORE, Selector, coding, descriptors, digest, layout, propose, rebuild
from arc_guard import arc_link, arc_event
from arc_stock import (ALSA_DEFAULT, CARRIERS, check_control, source_program, fedora_result,
                       tv_library, tv_program)
from arc_supervisor import Trial, FOURTH, supports_core
from firmware import HERE


def capture(tag):
    return json.loads((HERE / "build/advertise" / (tag+".json")).read_text())


STOCK = capture("hdmi1")
RAW = bytes.fromhex(STOCK["ports"][2])
ORIG = rebuild(RAW, BUILTIN, b"")
PLAN = propose(3, ORIG, ORIG)
CONTROL = deepcopy(STOCK["edid"])
for item in CONTROL["data"]:
    if item["inputPort"] == 3:
        item.update(sads=BUILTIN.hex(), sadb="")
for item in CONTROL["deviceInfo"]:
    if item["inputPort"] == 3 and item["outputType"] == "external_arc":
        item.update(SADs=BUILTIN.hex(), SADB="")
DB = capture("model1")["samples"][-1]["db"]
HOME = "com.webos.app.hdmi1"
THREE = "com.webos.app.hdmi3"
STOCK_REQUEST = (3, {"earc_audio": BUILTIN.hex(), "hpd_reset": True})
TRIAL_REQUEST = (3, {"earc_audio": layout(PLAN.trial).audio.hex(), "hpd_reset": True})
REMOVAL = dict(owner=77, restored=True, removed=True, ram_clear=True)


def fed(raw=ORIG):
    return dict(edid=raw.hex(), digest=digest(raw))


def source_result(codec):
    link = PLAN.hashes[int(codec == "DTS")]
    spec = ["format: S16_LE", "channels: 2", "rate: 48000 (48000/1)"]
    ready = [codec, 127, spec, [4 if codec == "PCM" else 6, 130, 0, 2], link, CARRIERS[codec]]
    events = [["ready", ready]] + [["sample",[i/2,True,link,i]] for i in range(20)]
    events.append(["done",[0,20,[4,130,0,2],"closed",ALSA_DEFAULT,""]])
    return dict(events=events, exit=0, stderr="")


def frame(t, port=3, codec="PCM", owner=0, trial=False):
    link = PLAN.hashes[int(trial)] if port == 3 else digest(bytes.fromhex(STOCK["ports"][0]))
    rows = [["HDMI_PORT1","0","1","PCM","2","1"],["HDMI_PORT3","0","1","PCM","2","1"]]
    d = rows[0 if port == 3 else 1]
    d[1:5] = ["1","0","UNKNOWN" if codec == "DTS" else codec,"6" if codec == "AC3" else "2"]
    out = [t+400, ["0","0","0","1","PCM","1","0","0"],
           ["1","1","0","Pass-Through","1","2"], ["Off","1","0"]]
    return dict(begin=t, end=t+1500, owner=owner, hdmi=["1","1",codec,"48000","5184","468749"],
                outputs=out, arc_on="1", edid=link, decoders=rows)


def snap(t, port=1, codec="PCM", owner=0, model=False, trial=False):
    ports = list(STOCK["ports"])
    ports[2] = (PLAN.trial if trial else ORIG).hex()
    return dict(begin=t, end=t+100000, menu=dict(soundOutput="external_arc",
        soundOutputDigital="passThrough", eArcSupport="off", simplinkEnable="on",
        inputAudioFormatHDMI1="bitstream", inputAudioFormatHDMI3="bitstream"),
        front=HOME if port == 1 else THREE, owner=owner, stock=not owner,
        services=deepcopy(STOCK["services"]), cache=STOCK["cache"], ports=ports,
        controls=deepcopy(CONTROL), model="TrueHD+dts" if model else "TrueHD",
        db=deepcopy(DB if model else STOCK["profile"]["db"]),
        state=dict(audioDeviceType="arc", arcActivation="ARC", arcSADs="097f071507503d1ec0"),
        info=dict(eARC=False, arcHDMIPort=2),
        sample=frame(t+50000, port, codec, owner, trial))


def frames(t, codec):
    return [frame(t+i*190000, 3, codec, 77 if codec=="DTS" else 0, codec=="DTS") for i in range(35)]


def control(t, codec):
    r = dict(pre=snap(t), fed_before=fed(), fed_after=fed(), codec=codec, errors=[],
             nhk_before=[2,3], nhk_after=[5,6], fed=source_result(codec))
    r["tv"] = dict(before=snap(t+200000), switch=t+500000, active=snap(t+1000000,3,codec),
        frames=frames(t+1500000,codec), last=snap(t+8400000,3,codec),
        after=snap(t+9400000), guard=0, codec=codec, errors=[],
        log=["[%d.710000] aud_output _cb_output_status 706: ARC ac3 2 ch 2 acmod 48000 Hz." % (t//1000000)]
            if codec == "AC3" else [])
    return r


def stats(playing):
    n = int(playing)
    return dict(mode=7, selftest_passed=1, gate_open=1, gate_opened_by_us=1,
        probe_registered=1, input_probes_registered=2, hd_probes_registered=2,
        mute_registered=1,app_route=0,app_overrides=0,mix_clears=0,hd_name_fixes=0,
        format_changes=0,input_starts=n,input_properties=n,calls_matched=n,overrides=n,
        hd_status_accepts=n,mute_fixes=n)


def start_trial():
    trial = Trial(control(1000000,"PCM"),control(12000000,"AC3"))
    trial.prepare(snap(23000000), fed(), 23200000)
    request = trial.announcement(snap(24000000, model=True), 24200000, DB["configd_factory_db.json"])
    return trial, request


def playing():
    trial, _ = start_trial()
    trial.arm(snap(27000000,model=True,trial=True), fed(PLAN.trial), 27200000)
    trial.opened(snap(29000000,owner=77,model=True,trial=True), stats(False), 29200000)
    return trial


def evidence():
    return [snap(38000000,3,"DTS",77,True,True),stats(True),frames(30500000,"DTS"),
        ["[   30.120000] earc_route: hd status codec=5 output-type=3 matched=0 adec0-codec=48 "
         "started=1 adec1-codec=1 started=0 decoder=0: accepted",
         "[   30.121500] aud_output _cb_output_status 706: ARC ??? 2 ch 2 acmod 48000 Hz."],
        38200000]


class TestArc(unittest.TestCase):
    def test_observer_with_synthetic_proc_files(self):
        # Use the actual generated reader including its firmware and EDID checks.
        ns = {}
        exec(tv_library(False),ns)
        x = snap(200000)
        fixture = {"/sys/kernel/notes": bytes.fromhex(ns["BUILD"]),
                   "/sys/module/aud/parameters/audio_imc_sync_timeout": b"5\n"}
        for port, buf in enumerate(x["ports"],1):
            raw = bytes.fromhex(buf)
            lines = ["[0x%02x] | " % i + " ".join("[0x%02x]" % v for v in raw[i*16:i*16+16])
                     for i in range(len(raw)//16)]
            fixture["/proc/lg/hdmi20/port%d/edid" % (4-port)] = "\n".join(lines).encode()
        def block(name, fields, row):
            return "[%s]\n" % name + "".join(k+"="+v+"\n" for k,v in zip(fields.split(),row))
        audio = ns["AUDIO"]
        sample = x["sample"]
        fixture[audio+"hdmi"] = block("HDMI","HDMIConnected AudioData Codec SamplingRate N CTS",sample["hdmi"])
        for n, row in enumerate(sample["decoders"]):
            fixture[audio+"adec.p"+str(n)] = block("ADEC","Connect Start Mute CurCodec SrcChannel Open",row)
        fixture[audio+"sndout"] = "".join(block(name,attrs,row) for (name,attrs), row in zip([
            ("OPTIC","Open Connect Light Mute OutputCodec Codec_type Channel_num Sample_rate"),
            ("ARC","Open Connect Mute OutputCodec Codec_type Channel_num"),
            ("EARC","EArcOnOff Codec_type Channel_num")],sample["outputs"][1:])).replace(
                "[ARC]\n", "[ARC]\nArcOnOff=1\n")
        def fake_open(path, mode, **opts):
            return io.BytesIO(fixture[path]) if mode=="rb" else io.StringIO(fixture[path])
        path = SimpleNamespace(exists=lambda _:False, isdir=lambda _:False, isfile=fixture.__contains__)
        tick = iter(range(100000,200000,100))
        ns.update(os=SimpleNamespace(uname=lambda:SimpleNamespace(release="5.4.268-329.ptl4tv.5"),path=path),
                  open=fake_open, CLOCK=lambda:next(tick), foreground=lambda:HOME,
                  sound_call=lambda method,data:dict(returnValue=True,settings=x["menu"]),
                  luna_audio=lambda method:{"getARCState":x["state"],"getARCEDIDInfo":x["info"],
                             "getConfigs":{"configs":{"tv.model.edidType":"TrueHD"}}}[method],
                  edid_records=lambda:CONTROL, db_digest=lambda:x["db"],
                  identity_services=lambda:x["services"], cache_check=lambda:x["cache"])
        s = ns["arc_snapshot"]()
        arc_link(s,1)
        self.assertEqual(s["ports"],x["ports"])
        self.assertEqual(s["sample"]["decoders"],sample["decoders"])
        self.assertEqual(s["sample"]["outputs"][1:],sample["outputs"][1:])
        self.assertEqual(s["sample"]["hdmi"],sample["hdmi"])
        self.assertEqual(s["sample"]["arc_on"],"1")
        fixture["/sys/kernel/notes"] = b"wrong"
        with self.assertRaisesRegex(ValueError,"different build"):
            ns["arc_snapshot"]()

    def test_stock_and_guarded_profile(self):
        self.assertEqual(FOURTH, (digest(bytes.fromhex(STOCK["ports"][3])),
            capture("model1")["samples"][-1]["ports"][3]))
        self.assertEqual([coding(x) for x in descriptors(layout(PLAN.trial).audio)],[1,2,10,7])
        self.assertTrue(layout(PLAN.trial).audio.endswith(CORE))
        self.assertEqual(rebuild(PLAN.trial,BUILTIN,b""), ORIG)
        self.assertEqual(check_control(control(1000000,"PCM")), PLAN)
        self.assertEqual(check_control(control(12000000,"AC3")), PLAN)
        stereo = rebuild(RAW,bytes.fromhex("26097f07150750"),bytes.fromhex("835f0000"))
        p = propose(3,stereo,stereo)
        self.assertEqual(layout(p.trial).speaker, layout(stereo).speaker)
        self.assertEqual(layout(p.trial).audio.hex(),"29097f071507503d04c0")

    def test_edid_rejections(self):
        for port, tv, source in [(1,ORIG,ORIG),(2,ORIG,ORIG),(3,RAW,RAW),(3,ORIG,RAW),
                (3,PLAN.trial,PLAN.trial),(3,ORIG[:-1],ORIG[:-1]),
                (3,bytes(512),bytes(512))]:
            with self.assertRaises(ValueError):
                propose(port,tv,source)
        corrupt = bytearray(ORIG)
        corrupt[261] ^= 1
        with self.assertRaisesRegex(ValueError,"checksum"):
            layout(bytes(corrupt))
        with self.assertRaises(ValueError):
            bad = rebuild(ORIG,BUILTIN_DTS,b"")
            propose(3,bad,bad)

    def test_receiver_sads(self):
        for raw in ("097f071507503d1ec0","29097f071507503d1ec0","3D04C0","3e1fc0"):
            self.assertTrue(supports_core(raw))
        for raw in (None, [], "", "DTS", "xyzxyz", "097f07150750", "5f7e07", "3d02c0",
                    "3d0480","3904c0","ff1ec0","3d04c"):
            self.assertFalse(supports_core(raw))

    def test_static_with_independent_selector_readback(self):
        original = Selector(False, "26097f07150750")
        def static(s, active=False):
            s["controls"]["data"][0]["ctrlType"] = 0
            s["selector3"] = Selector(True,layout(PLAN.trial).audio.hex()) if active else original
            return s
        first, second = control(1000000,"PCM"),control(12000000,"AC3")
        for row in (first,second):
            static(row["pre"])
            for phase in ("before","active","last","after"):
                static(row["tv"][phase])
        trial = Trial(first, second)
        trial.prepare(static(snap(23000000)),fed(),23200000)
        s = static(snap(24000000,model=True))
        s["ports"][2] = rebuild(ORIG,BUILTIN_DTS,b"").hex()
        self.assertEqual(trial.announcement(s,24200000,DB["configd_factory_db.json"]),
                         (3,dict(TRIAL_REQUEST[1],is_earc=True)))
        trial.arm(static(snap(27000000,model=True,trial=True),True),fed(PLAN.trial),27200000)
        restore = trial.restore_request(static(snap(30000000,trial=True),True),30200000)
        self.assertEqual(restore,(3,dict(earc_audio=original.stored,is_earc=False,hpd_reset=True)))
        self.assertFalse(trial.finish(static(snap(32000000)),fed(),32200000))

    def test_recorded_earc_is_never_arc(self):
        seen = 0
        for tag in ("fed-opt-arc0","fed-opt-arc2","fed-opt-arc3"):
            t = capture(tag)["tv"]
            for signal, ports in zip(t["signal"], t["port_state"]):
                x = snap(0,3)
                x["sample"]["outputs"] = ports[1]
                x["state"]["arcActivation"] = signal[4]
                with self.assertRaises(ValueError):
                    arc_link(x,3)
                seen += 1
        self.assertGreater(seen,30)
        # Exercise the parser on the earlier genuine format messages too.
        log = capture("fed-opt-arc2")["tv"]["out"]
        self.assertEqual(arc_event(log,17724000000,17725000000,"DTS",0),17724284520)
        dolby = json.loads((HERE/"vlc-dolby-live.json").read_text())["run"]["log"]
        self.assertEqual(arc_event(dolby,262000000,263000000,"AC3",1),262576606)

    def test_route_loss(self):
        edits = [(("state","arcActivation"),"eARC"),(("state","audioDeviceType"),"unknown"),
                 (("info","eARC"),True),(("info","arcHDMIPort"),3),
                 (("sample","outputs",3,0),"On"), (("sample","outputs",2,2),"1"),
                 (("sample","outputs",1,0),"1"),(("menu","simplinkEnable"),"off"),
                 (("menu","inputAudioFormatHDMI3"),"pcm"),(("menu","soundOutputDigital"),"auto"),
                 (("menu","soundOutput"),"tv_speaker"),(("sample","hdmi",4),"0"),
                 (("sample","hdmi",5),"0"),(("sample","hdmi",1),"0"),
                 (("sample","decoders",0,2),"1"),(("sample","decoders",1,1),"1"),
                 (("sample","decoders",0,0),"HDMI_PORT3"),(("sample","outputs",2,3),"PCM")]
        for path, val in edits:
            with self.subTest(path=path), self.assertRaises(ValueError):
                record = control(12000000,"AC3")
                ref = record["tv"]["last"]
                for attr in path[:-1]:
                    ref = ref[attr]
                ref[path[-1]] = val
                check_control(record)

    def test_fixed_silent_sources(self):
        for codec in CARRIERS:
            txt = source_program(codec,PLAN)
            self.assertIn(b"hdmi:CARD={TV_ID},DEV=0",txt)
            self.assertIn(b"TV_ELD.parent",txt)
            self.assertNotIn(b"amixer\",\"-c2\"",txt)
            self.assertNotIn(b"set-default-sink",txt)
            self.assertIn(PLAN.hashes[int(codec=="DTS")].encode(),txt)
            result = source_result(codec)
            fedora_result(result, codec, PLAN.hashes[int(codec=="DTS")])
            result["events"][-1][1][2][0] = 6
            with self.assertRaises(ValueError):
                fedora_result(result,codec,PLAN.hashes[int(codec=="DTS")])
        with self.assertRaises(ValueError):
            source_program("DTS_HD",PLAN)
        with self.assertRaises(ValueError):
            tv_program("DTS",PLAN.hashes[1])
        self.assertNotIn(b"launch",tv_program())

    def test_compiled_stock_switch_and_return(self):
        # Run the exact TV wrapper with fake processes and HDMI observations.
        for broken in (False, True):
            namespace = {}
            exec(tv_library(True),namespace)
            switches, writes = [], []
            points = [snap(200000),snap(1000000,3),snap(9500000,3),snap(10600000)]
            if broken:
                points[1]["state"]["arcActivation"] = "eARC"
                del points[2]
            namespace.update(signal=SimpleNamespace(SIGHUP=1,SIGPIPE=2,SIG_IGN=0,
                signal=lambda *a:None), time=SimpleNamespace(sleep=lambda x:None),
                os=SimpleNamespace(write=lambda fd,v:writes.append(v),close=lambda fd:None,
                                   waitpid=lambda *a:(1,0)),
                CLOCK=lambda:500000, arc_snapshot=lambda:points.pop(0),
                edid_digest=lambda p:digest(bytes.fromhex(snap(0)["ports"][p-1])),
                arc_lease=lambda:(1,2), lg_app=lambda m,p:switches.append(p) or {"ok":True},
                foreground=lambda:THREE if switches[-1]==3 else HOME,
                values=lambda name:dict(Codec="PCM",AudioData="1"),
                arc_observe=lambda s:frames(1500000,"PCM"), audio_events=lambda:[])
            result = namespace["stock_switch"]("PCM", PLAN.hashes[0])
            self.assertEqual(switches,[3,1])
            self.assertEqual(writes,[b"D"])
            self.assertEqual(bool(result["errors"]),broken)
            self.assertEqual(result["after"]["front"],HOME)

    def test_one_shot_and_restore(self):
        for already in (True,False):
            trial = playing()
            trial.observe(*evidence())
            req = trial.restore_request(snap(40000000,trial=not already),40200000)
            self.assertEqual(req, None if already else STOCK_REQUEST)
            self.assertTrue(trial.finish(snap(43000000),fed(),43200000,REMOVAL,source_result("DTS")))
            with self.assertRaises(ValueError):
                trial.prepare(snap(45000000),fed(),45200000)

    def test_lost_reply_and_timeout(self):
        trial, request = start_trial()
        self.assertEqual(request,TRIAL_REQUEST)
        with self.assertRaises(ValueError):
            trial.announcement(snap(26000000,model=True),26200000,DB["configd_factory_db.json"])
        self.assertEqual(trial.restore_request(snap(28000000,trial=True),28200000),
                         STOCK_REQUEST)
        with self.assertRaises(ValueError):
            trial.restore_request(snap(30000000,trial=True),30200000)
        self.assertFalse(trial.finish(snap(32000000),fed(),32200000))
        for t, peer in [(27000000,fed()),(41000000,fed(PLAN.trial))]:
            trial,_ = start_trial()
            with self.assertRaises(ValueError):
                trial.arm(snap(t,model=True,trial=True),peer,t+200000)
            self.assertEqual(trial.state,"aborted")

    def test_never_overwrite_other_profile_or_static_table(self):
        trial = Trial(control(1000000,"PCM"),control(12000000,"AC3"))
        trial.base["controls"]["data"][0]["ctrlType"] = 0
        with self.assertRaisesRegex(ValueError,"static"):
            trial.prepare(dict(snap(23000000),controls=trial.base["controls"]),fed(),23200000)
        trial,_ = start_trial()
        snapshot = snap(30000000)
        snapshot["ports"][2] = RAW.hex()
        with self.assertRaises(ValueError):
            trial.restore_request(snapshot,30200000)

    def test_driver_and_output_rejections(self):
        for problem in ("stale","dts_hd","missing","extra","stalled","mute","mixed","wrong_slot",
                        "owner","late","gap","reordered","accepted_twice","pcm_return"):
            with self.subTest(problem=problem):
                trial = playing()
                args = evidence()
                if problem=="stale":args[3][1]=args[3][1].replace("30.","25.")
                if problem=="dts_hd":args[2][-1]["hdmi"][2]="DTS_HD"
                if problem=="missing":args[3].clear()
                if problem=="extra":args[1]["hd_status_accepts"]=2
                if problem=="stalled":args[2][-1]["hdmi"][1]="0"
                if problem=="mute":args[2][8]["outputs"][2][2]="1"
                if problem=="mixed":args[1]["mix_clears"]=1
                if problem=="wrong_slot":args[3][0]=args[3][0].replace("matched=0","matched=1")
                if problem=="owner":args[2][1]["owner"]=54
                if problem=="late":args[4]+=22000000
                if problem=="gap":del args[2][-6:-2]
                if problem=="reordered":args[2][-3],args[2][-2]=args[2][-2],args[2][-3]
                if problem=="accepted_twice":args[3].insert(0,args[3][0])
                if problem=="pcm_return":args[3].append("[37.200000] _cb_output_status ARC pcm 2 ch 2 acmod 48000 Hz.")
                with self.assertRaises(ValueError):
                    trial.observe(*args)
                self.assertEqual(trial.state,"aborted")
                with self.assertRaises(ValueError):
                    trial.observe(*evidence())

    def test_unverified_cleanup(self):
        for fault in ("db","PCM","EDID","module","removal"):
            trial = playing()
            trial.observe(*evidence())
            trial.restore_request(snap(40000000),40200000)
            after = snap(43000000)
            removal = dict(REMOVAL)
            if fault=="db":after["db"]=DB
            if fault=="PCM":after["sample"]["hdmi"][1]="0"
            if fault=="EDID":after["ports"][2]=PLAN.trial.hex()
            if fault=="module":after["stock"]=False
            if fault=="removal":removal["restored"]=False
            with self.assertRaises(ValueError):
                trial.finish(after,fed(),43200000,removal,source_result("DTS"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
