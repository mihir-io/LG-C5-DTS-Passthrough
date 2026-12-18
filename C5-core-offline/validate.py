"""Offline only. Compile C5 decisions, then execute tests in two isolated ARM64 CPUs."""
from collections import Counter
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

project = Path(__file__).resolve().parent
BUILD = project / "build"
dest = BUILD / "validation.json"
if __name__ == "__main__" and dest.is_file():
    # Clear the previous run before even checking dependencies or fixtures.
    dest.unlink()
cached_packages = project / ".cache" / "py"
if cached_packages.is_dir():
    sys.path.insert(0, str(cached_packages))

from firmware import HERE, load, check
from lg_audio import (C5, AUDIO, INPUT, DEC, MIXER, OUT, ROUTER, SINK,
                      CONNECT, CODEC, START, GATE, STOP, INPUT_PREPARE)
from policy import Action, Policy, synthetic, OUTPUT, CLOSED, IDLE, FLAGS
from target import captured, verify
from transport import Transaction, simulated_input, graph_bits

STAGE2 = HERE.parent / "Stage2-core"
TRACE = json.loads(captured("C5-Stage-2-evidence.json"))
ROWS = list(csv.DictReader(io.StringIO(captured("Stage2-core/measurements.csv"))))
DTS = (STAGE2/"silent.iec").read_bytes()
CORE = DTS[:2048]
AC3 = (STAGE2/"control/ac3.iec").read_bytes()
FALLBACK = (2,1,0,0,1)
RESULTS = {}


def toolchain():
    BUILD.mkdir(exist_ok=True)
    env = os.environ.copy()
    env["ZIG_GLOBAL_CACHE_DIR"] = str(HERE/".cache/zig")
    env["ZIG_LOCAL_CACHE_DIR"] = str(HERE/".cache/local")
    zig = os.environ.get("C5_ZIG") or shutil.which("zig")
    if not zig and "TEMP" in env:
        cached = Path(env["TEMP"])/"onn-hal-arm-zig-20261214/ziglang/zig.exe"
        if cached.is_file():
            check(sha256(cached.read_bytes()).hexdigest() ==
                  "d408dd38eed3e5204af841bcebf70502a4dbbb8399a3a3262be55059370bc018",
                  "local compiler changed, specify C5_ZIG")
            zig = str(cached)
    check(zig, "Set C5_ZIG to a local Zig 0.15.2 executable")
    version = subprocess.check_output([zig, "version"], text=True, env=env).strip()
    check(version == "0.15.2", "untested Zig version " + version)
    return zig, version, env


def compile_policy(*, output_status=False):
    zig, version, env = toolchain()
    name = "c5-output.elf" if output_status else "c5.elf"
    command = [zig, "cc", "-target", "aarch64-freestanding-none", "-std=c11", "-O2",
               "-mgeneral-regs-only", "-Wall", "-Wextra", "-Werror", "-ffreestanding",
               "-fno-stack-protector", "-fno-pie", "-nostdlib", "-Wl,-e,c5_step",
               "-o", "build/"+name, "core.c"]
    if output_status:
        command.extend(["output.c", "-Wl,-u,c5_report"])
    subprocess.run(command, env=env, cwd=HERE, check=True)
    elf = (BUILD/name).read_bytes()
    RESULTS["build"] = dict(zig=version, compiler=command[1:], elf_sha256=sha256(elf).hexdigest(),
                            kind="Freestanding emulator executable, no kernel module or host imports")
    return elf


def signature(m):
    """Only observed *requests* at the stub boundary."""
    return {
        "codec_field":m.r(m.adec+20), "started":m.r(m.adec+10,1),
        "internal_selection":[args[1] for args in m.arguments("set_codec")],
        "decoder_properties":{k.split("=")[0]:v for obj,k,v in m.props if obj == m.r(DEC+0x20)},
        "decoder_uid_returned":bool(m.r(DEC+0x24)),
        "hdmi_properties":{k.split("=")[0]:v for obj,k,v in m.props if obj == m.r(INPUT+0x44)},
        "stock_route":[list(args[2:]) for args in m.arguments("route_in")],
        "effective_route":[list(args[2:]) for args in m.arguments("route_effective")],
        "renderer_and_mixer_requests":graph_bits(m,gain_link=False,exclusive=False) & 3 == 3,
        "compressed_ingress_requests":graph_bits(m,gain_link=False,exclusive=False) & 48 == 48,
    }


class Cases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image, cls.module = load()
        RESULTS["target"] = verify(cls.image,cls.module)
        cls.p = Policy(compile_policy())
        cls.m = C5(cls.image)

    def setUp(self):
        self.p.reset()
        self.m.reset()

    def begin(self, index=1, codec=48, hdmi=4, candidate=True, port=3,
              active=False, mode=1, info=0, speed=1000, reply=None, dummy=0, failed=None, **scope):
        m,p = self.m,self.p
        p.reset()
        m.reset(index=index,hdmi=hdmi,active=active,connected=False)
        m.failed_edge=failed
        self.assertEqual(m.ctl(CONNECT,port+5),0)
        self.assertEqual(m.arguments("bind_input")[-1][1:4],(index,2,port))
        self.assertEqual(m.r(m.adec+12), port+5)
        if reply is not None:
            m.decoder_reply=reply
        m.dummy_reply=dummy
        m.w(ROUTER+0x554,mode,1)  # Exercise both eARC dispatch branches.
        m.w(0x226ba58+index*4,speed)
        if candidate:
            m.policy,m.view,m.packet = p,synthetic(index,**scope),CORE
        result = m.ctl(CODEC,codec),m.ctl(START)
        if info:
            m.w(DEC+0x44,info)  # Synthetic post-start decoder report.
        return result

    def routed(self, index=1, active=False, mode=1):
        m = self.m
        self.assertEqual(self.begin(index=index,active=active,mode=mode),(0,0))
        self.assertEqual(m.earc_control(FALLBACK),0)
        self.assertEqual([a["action"] for a in m.decisions],
                         [Action.ACCEPT_CORE,Action.REQUEST_BYPASS])
        self.assertEqual(m.gates,[0])
        self.assertEqual(m.run(GATE),0)
        return simulated_input(m)

    def tx(self, model):
        return Transaction(self.p,self.m.view,CORE,model)

    def test_01_exact_inputs(self):
        for a,b in ((self.image[:-1],self.module),(self.image,self.module[:-1])):
            with self.assertRaises(ValueError):
                verify(a,b)
        self.assertEqual(sha256(DTS).hexdigest(),TRACE["dtsFixture"]["iecSHA256"])
        self.assertEqual(sha256(AC3).hexdigest(),TRACE["control"]["fixture"][-1])
        self.assertEqual(len(DTS),750*2048)
        self.assertEqual(self.m.run(GATE),0)
        # Each original frame, including word ordering and pad bytes.
        verified = json.loads(subprocess.check_output([sys.executable,"-B",str(STAGE2/"verify.py")]))
        self.assertEqual(verified,TRACE["dtsFixture"])
        for i in range(750):
            self.assertEqual(self.p.packet_ok(DTS[i*2048:(i+1)*2048]),1)
        for bad in [AC3[:6144],AC3[:2048],b"",CORE[:-1],CORE+b"\0",bytes(2048)]:
            self.assertFalse(self.p.packet_ok(bad))
        for pos,value in [(0,0),(4,17),(4,12),(5,1),(7,0),(9,0),(10,3),
                          (12,0),(14,0),(15,0),(17,0),(1900,55)]:
            bad = bytearray(CORE)
            bad[pos]=value
            self.assertFalse(self.p.packet_ok(bytes(bad)),pos)
        RESULTS["bursts"] = {"verified":750,"type":11,"transport_channels":2,"hz":48000,
                             "decoded_silent_samples":verified["verifiedSilentSamples"],
                             "scope":"Stage 2 sample, 512 samples per frame, 1024 payload bytes"}

    def test_02_baseline_rejection_and_isolation(self):
        denied = 0
        for index in [0,1]:
            for codec,hdmi in [(48,4),(49,11),(50,12),(51,202),(52,202),(53,202)]:
                for candidate in ([False] if codec==48 else [False,True]):
                    with self.subTest(index=index,codec=codec,candidate=candidate):
                        self.assertEqual(self.begin(index,codec,hdmi,candidate),(0xffffffff,0xffffffff))
                        self.assertEqual(self.m.r(self.m.adec+20),0)
                        self.assertFalse(self.m.arguments("set_codec"))
                        self.assertFalse(self.m.r(self.m.adec+10,1))
                        self.assertEqual(self.p.state["phase"],IDLE)
                        denied+=1
            for port in (0,1,2):
                self.assertNotEqual(self.begin(index,port=port)[0],0)
            for speed in (0,500,2000):
                self.assertNotEqual(self.begin(index,speed=speed)[0],0)
        RESULTS["negative_decoder_cases"] = denied

    def test_03_admission_vs_routing(self):
        m = self.m
        for i in (0,1):
            self.assertEqual(self.begin(i),(0,0))
            m.policy=None  # Isolate the effect of admission without changing routing.
            m.earc_control(FALLBACK)
            admission = signature(m)
            self.assertEqual(admission["internal_selection"],[2])
            self.assertEqual(admission["decoder_properties"]["codec"],"AC3")
            self.assertEqual(admission["hdmi_properties"]["codec"],0)
            self.assertEqual(admission["hdmi_properties"]["mode"],1)
            self.assertEqual(admission["hdmi_properties"]["data-drop-mode"],2)
            self.assertFalse(admission["renderer_and_mixer_requests"])
            self.assertEqual(admission["effective_route"],[[0,0,0]])
            for active in (False,True):
                for flag in (0,1):
                    model = self.routed(i,active,flag)
                    result = signature(m)
                    self.assertEqual(result["codec_field"],48)
                    self.assertEqual(result["started"],1)
                    self.assertEqual(result["stock_route"],[[0,0,0]])
                    self.assertEqual(result["effective_route"],[[0,1,0]])
                    self.assertTrue(result["renderer_and_mixer_requests"])
                    self.assertEqual(m.arguments("connect_renderer")[-1][1:5],(i,256,MIXER,256))
                    self.assertIn((MIXER,256,SINK,0),[r[:4] for r in m.arguments("connect")])
                    self.assertEqual(result["hdmi_properties"]["data-drop-mode"],1)
                    self.assertEqual(result["hdmi_properties"]["drop-output-data"],1)
                    self.assertEqual(result["hdmi_properties"]["drop"],1)
                    self.assertNotIn("start",result["hdmi_properties"])
                    self.assertEqual(m.r(AUDIO+0x20+(1-i)*0x60+20),0)
                    self.assertEqual(m.r(OUT+0x38,1),1)
                    self.assertTrue(result["compressed_ingress_requests"])
                    self.assertEqual(model.graph,63)
        RESULTS["admission_only"]=admission
        RESULTS["admission_and_route"]=result
        RESULTS["route_combinations"]=8

    def test_04_controls_unchanged(self):
        output = {}
        for index in (0,1):
            for name,codec,hdmi,ctl,info,dsp,route in [
                    ("PCM",1,2,(2,1,2,0,0),1,0,[0,1,0]),
                    ("AC3",16,3,(2,2,0,0,0),2,1,[1,1,0]),
                    ("EAC3",17,14,(2,5,0,0,0),2,2,[2,1,0])]:
                results=[]
                for enabled in (False,True):
                    self.assertEqual(self.begin(index,codec,hdmi,enabled,info=info),(0,0))
                    self.assertEqual(self.m.earc_control(ctl),0)
                    results.append(signature(self.m))
                    self.assertEqual(results[-1]["hdmi_properties"]["codec"],dsp)
                    self.assertEqual(results[-1]["hdmi_properties"]["start"],1)
                    self.assertEqual(results[-1]["hdmi_properties"]["drop"],0)
                    self.assertEqual(results[-1]["hdmi_properties"]["drop-output-data"],0)
                    self.assertEqual(results[-1]["effective_route"],[route])
                    self.assertTrue(results[-1]["compressed_ingress_requests"])
                    self.assertEqual(self.p.state["phase"],IDLE)
                self.assertEqual(results[0],results[1])
                output[name]=results[0]
        RESULTS["synthetic_controls"] = output

    def test_05_negative_scope_matrix(self):
        negative = [
            *(dict(flags=FLAGS ^ (1<<bit)) for bit in range(14)),
            dict(adec_open=0),dict(adec_started=1),dict(dsp_started=1),dict(decoder_uid=77),
            dict(dsp_uid=0),dict(epoch=0),dict(adec=2),dict(dsp_owner=0),
            dict(selected_adec=0),dict(hz=192000),dict(channels=8),dict(port=2),
            dict(connection=7),dict(mix=2),dict(speed=500),dict(source_frames=0),
            dict(source_frames=384001),dict(observed_ms=101),dict(clock_ms=351),
            *(dict(output_mask=m) for m in (0,1,2,4,16,33,48,0x800)),
            *(dict(hdmi_type=k) for k in (0,1,2,3,5,11,12,13,14,16,202,203,1004)),
            *(dict(public_codec=k) for k in range(67) if k!=48)]
        for change in negative:
            self.p.reset()
            self.assertEqual(self.p.step(synthetic(**change),CORE)["action"],Action.STOCK,change)
            self.assertEqual(self.p.state["phase"],IDLE)
        for change in (dict(adec_started=0),dict(epoch=2),dict(dsp_uid=99),dict(output_mask=0x30),
                       dict(dsp_owner=0),dict(original_format=1),dict(original_bypass=1),
                       dict(clock_ms=99,observed_ms=99),dict(clock_ms=2000,observed_ms=2000)):
            self.p.reset()
            self.p.step(synthetic(),CORE)
            view=synthetic(event=OUTPUT,adec_started=1)
            view.update(change)
            self.assertEqual(self.p.step(view,CORE)["action"],Action.RESTORE,change)
            self.assertEqual(self.p.step(synthetic(),CORE)["action"],Action.STOCK)
            self.assertEqual(self.p.state["phase"],CLOSED)
        RESULTS["scope_refusals"]=len(negative)

    def test_06_status_is_not_proof(self):
        m,p=self.m,self.p
        for event in range(5):
            self.assertEqual(m.callback(event),event)
        self.assertEqual([a[:2] for a in m.arguments("earc_format")],[(0,48000)]+[(1,48000)]*4)
        self.assertEqual([a[0] for a in m.arguments("earc_mute")],[1,0]*5)
        for event in (5,6,7,48,0xffffffff):
            self.assertFalse(p.status_allowed(3,event))
        self.routed()
        for event in list(range(8))+[48,0xffffffff]:
            self.assertIsNone(m.callback(event))
            self.assertTrue(p.status_allowed(2,event))
        self.assertFalse(m.arguments("earc_format"))
        self.assertFalse(m.arguments("earc_mute"))
        RESULTS["output"]={"synthetic_stock_events_run":[0,1,2,3,4],
                           "stock_HAL_argument":[0,1,1,1,1],
                           "verified_DTS_event":None, "unmute":False}


    def test_07_recorded_signals(self):
        """No captured row alone authorizes an intervention. The earlier traces
        lack independent renderer-mute proof and a synchronized burst witness."""
        counts = Counter()
        for row in ROWS:
            code = row["hdmi_codec"]
            counts[row["run"],code]+=1
            v=synthetic(int(row["adec_id"]),hdmi_type={"DTS":4,"AC3":3,"PCM":2}.get(code,1),
                        port=int(row["dsp_port"]),hz=int(row["hdmi_hz"]),
                        channels=int(row["dsp_channels"]),dsp_owner=int(row["dsp_id"]),
                        adec_started=int(row["adec_started"]),dsp_started=int(row["dsp_started"]),
                        dsp_uid=int(row["dsp_uid"],16), source_frames=0,
                        flags=FLAGS & ~(1024 | 2048))
            self.assertEqual(self.p.step(v,CORE)["action"],Action.STOCK)
        expected = {
            ("DTS_off","NO_AUDIO"):2, ("DTS_off","PCM"):45,
            ("DTS_on","NO_AUDIO"):3, ("DTS_on","PCM"):41, ("DTS_on","DTS"):35,
            ("AC3_control","NO_AUDIO"):2, ("AC3_control","PCM"):46, ("AC3_control","AC3"):15}
        self.assertEqual(dict(counts),expected)
        dts=[r for r in ROWS if r["hdmi_codec"]=="DTS"]
        self.assertEqual([int(r["sample"]) for r in dts],list(range(43,51))+list(range(52,79)))
        self.assertEqual(self.begin(candidate=False),(0xffffffff,0xffffffff))
        RESULTS["stock_dts_before_routing"]=signature(self.m)
        for r in dts:
            self.assertEqual((int(r["adec_started"]),r["adec_current"],r["dsp_started"],
                              r["earc_alsa92"],r["graph_to_output3"]),
                             (self.m.r(self.m.adec+10,1),"UNKNOWN","0","2,1,0,0,1",
                              "mixer_0_out0 -> output_3_in0"))
        self.assertEqual(self.begin(codec=16,hdmi=3,candidate=False,info=2),(0,0))
        ac3=[r for r in ROWS if r["hdmi_codec"]=="AC3"]
        self.m.earc_control(list(map(int,ac3[0]["earc_alsa92"].split(","))))
        facts=signature(self.m)
        self.assertTrue(facts["renderer_and_mixer_requests"])
        for r in ac3:
            self.assertEqual((int(r["adec_started"]),int(r["dsp_codec"]),int(r["dsp_mode"]),
                              r["graph_to_output3"]),
                             (facts["started"],facts["hdmi_properties"]["codec"],
                              facts["hdmi_properties"]["mode"],"mixer_0_out100 -> output_3_in0"))
        # Replay the loss and retained signal in order. No restart on held type.
        self.p.reset()
        self.p.step(synthetic(),CORE)
        loss=synthetic(hdmi_type=1,flags=FLAGS & ~16,event=OUTPUT)
        self.assertEqual(self.p.step(loss,CORE)["action"],Action.RESTORE)
        for _ in dts[8:]:
            self.assertEqual(self.p.step(synthetic(),CORE)["action"],Action.STOCK)
        RESULTS["capture"]={"rows":len(ROWS),"decisions_from_historical_rows":0,
                            "initial_DTS_rows":8,"retained_DTS_rows":27,
                            "ac3_reference_rows":len(ac3)}

    def test_08_dsp_order_and_quiescence(self):
        model=self.routed()
        with self.tx(model) as tx:
            configured=tx.prepare()
            self.assertEqual(configured,dict(codec=5,mode=1,start=1,drop=0,
                              **{"data-drop-mode":1,"drop-output-data":0}))
            self.assertEqual(model.log[-2:],[("start",1),("drop",0)])
            for i in range(1,8):
                self.assertEqual(tx.observe(100+i*1000,i*48000,11,i*3000,i*220),
                                 Action.HOLD_MUTED)
            self.assertTrue(model.renderer_muted)
            # Exact deadline, despite ongoing progress.
            self.assertEqual(tx.observe(8100,384000,11,24000,1760),Action.RESTORE)
        self.assertEqual(model.log[6:8],[("drop",1),("start",0)])
        self.assertEqual(model.values,tx.original)
        self.assertTrue(tx.closed and not tx.dirty)
        self.assertEqual(self.p.state["phase"],CLOSED)
        log = model.log[:]
        tx.close()
        self.assertEqual(log,model.log)
        RESULTS["model"]={"properties_after_prepare":configured, "journal":log,
                          "restored":model.values,"max_window_ms":8000,"receiver_lock":None}

    def test_09_dsp_declines_and_source_loss(self):
        for bit in [1,2,4,8,16,32]:
            model=self.routed()
            model.graph ^= bit
            with self.assertRaises(ValueError), self.tx(model) as tx:
                tx.prepare()
            self.assertEqual(model.log,[])
        for key,value in (("codec",1),("mode",4),("start",1),("drop",0),
                          ("drop-output-data",0),("data-drop-mode",2)):
            model=self.routed()
            model.values[key]=value
            with self.assertRaises(ValueError), self.tx(model) as tx:
                tx.prepare()
            self.assertFalse(model.log)
        for change in ("codec","mode","drop-output-data","data-drop-mode","stalled","irq",
                       "source","burst","earc","mute","graph","replug"):
            model=self.routed()
            with self.tx(model) as tx:
                tx.prepare()
                self.assertEqual(tx.observe(200,4096,11,100,3),Action.HOLD_MUTED)
                if change in ("codec","mode","data-drop-mode"):
                    model.values[change]=0
                if change=="drop-output-data":
                    model.values[change]=1
                if change=="graph":
                    model.graph=0
                if change=="earc":
                    tx.view["flags"] &= ~32
                if change=="mute":
                    tx.view["flags"] &= ~512
                if change=="replug":
                    tx.view["flags"] &= ~8
                self.assertEqual(tx.observe(300,4096 if change=="source" else 8192,
                                             17 if change=="burst" else 11,
                                             100 if change=="stalled" else 200,
                                             3 if change=="irq" else 7),Action.RESTORE)
            self.assertEqual(model.values,tx.original)
        model=self.routed()
        tx=self.tx(model)
        tx.prepare()
        before=list(model.log)
        model.owner=(2,0,99,77)
        with self.assertRaisesRegex(ValueError,"replaced"):
            tx.close()
        self.assertTrue(tx.dirty and not tx.closed)
        self.assertEqual(model.log,before)
        model=self.routed()
        tx=self.tx(model)
        tx.prepare()
        before=list(model.log)
        model.renderer_muted=False
        with self.assertRaisesRegex(ValueError,"mute"):
            tx.close()
        self.assertTrue(tx.dirty and not tx.closed)
        self.assertEqual(model.log,before)
        model.renderer_muted=True
        tx.close()
        self.assertTrue(tx.closed and not tx.dirty)
        self.assertEqual(model.values,tx.original)

    def test_10_cleanup_faults(self):
        # Fail each of 6 prepare operations and 8 recovery operations, at
        # write time and after a write has taken effect. Never infer success.
        for fault in ("write","readback"):
            for n in range(14):
                model=self.routed()
                model.fault=(fault,n)
                tx=self.tx(model)
                with self.assertRaises(IOError),tx:
                    tx.prepare()
                if n >= 6:
                    self.assertTrue(tx.dirty and not tx.closed)
                    self.assertEqual(len(model.log),n+1)
                    model.fault=()
                    tx.close()  # A distinct, explicit model-only recovery attempt.
                self.assertTrue(tx.closed and not tx.dirty)
                self.assertEqual(tx.original,model.values)
                self.assertTrue(model.renderer_muted)
        RESULTS["simulated_io_faults"] = {"prepare":12,"recovery":16,
              "unreported_failures":0,"changed_owner_writes":0}

    def test_11_driver_rechecks(self):
        # A real route call for a different output is never redirected.
        for selector in (0x10,0x20|1,0x800):
            self.assertEqual(self.begin(),(0,0))
            self.m.w(OUT+0x14,selector)
            self.m.route()
            self.assertEqual(self.m.arguments("route_in"),self.m.arguments("route_effective"))
            self.assertEqual(self.p.state["phase"],CLOSED)
        for field in ("uid","open","started","connection","speed","codec"):
            self.assertEqual(self.begin(),(0,0))
            m=self.m
            loc,size={"uid":(INPUT+0x44,4),"open":(m.adec+8,1),
                      "started":(m.adec+10,1),"connection":(m.adec+12,4),
                      "speed":(0x226ba58+4*m.index,4),"codec":(m.adec+20,4)}[field]
            m.w(loc,0,size)
            m.route()
            self.assertEqual(m.arguments("route_in"),m.arguments("route_effective"))
            self.assertEqual(self.p.state["phase"],CLOSED)
        self.assertEqual(self.begin(),(0,0))
        self.m.route(mix=1)
        self.assertEqual(self.m.arguments("route_effective")[-1][2:],(0,1,1))
        self.assertEqual(self.m.run(GATE),0)


    def test_12_fallback_field_comparison(self):
        observed = {}
        for i in (0,1):
            for mode in (0,1):
                for field in (0,1):
                    self.assertEqual(self.begin(index=i, mode=mode),(0,0))
                    m=self.m
                    m.policy=None   # Characterize the stock route after admission alone.
                    self.assertEqual(m.earc_control((*FALLBACK[:4],field)),0)
                    sig=signature(m)
                    self.assertEqual(sig["stock_route"],[[0,1-field,0]])
                    self.assertEqual(sig["hdmi_properties"]["codec"],0)
                    self.assertEqual(sig["hdmi_properties"]["data-drop-mode"],1+field)
                    observed[str(field)]=dict(route=sig["stock_route"][0],dsp_codec=0,
                                              data_drop_mode=1+field)
        RESULTS["control_last_field_after_admission"]=observed

    def test_13_lost_events_and_route_restore(self):
        # A stale session must expire even if audio callbacks never arrive.
        for i in (0,1):
            for active in (False,True):
                for mode in (0,1):
                    model=self.routed(i,active,mode)
                    m=self.m
                    with self.tx(model) as t:
                        t.prepare()
                        self.assertEqual(t.tick(1600),Action.HOLD_MUTED)
                        self.assertEqual(t.tick(1601),Action.RESTORE)
                        self.assertTrue(t.closed)
                        self.assertEqual(model.values,t.original)
                        self.assertEqual(self.p.state["phase"],CLOSED)
                    self.assertEqual(m.edges,{"renderer","mixer"})
                    # Withdrawing the decision alone does not unwind the graph.
                    m.policy=None
                    m.calls.clear()
                    m.props.clear()
                    self.assertEqual(m.earc_control(FALLBACK),0)
                    self.assertEqual(m.r(OUT+0x11,1),0)
                    self.assertEqual(m.r(OUT+0x38,1),0)
                    self.assertFalse(m.edges)
                    self.assertEqual(m.ingress,{"input","decoder"})
                    self.assertIn((MIXER,256), [a[:2] for a in m.arguments("disconnect_renderer")])
                    self.assertIn((SINK,0), [a[:2] for a in m.arguments("disconnect")])
                    self.assertEqual(signature(m)["hdmi_properties"]["data-drop-mode"],2)
                    self.assertEqual(signature(m)["effective_route"],[[0,0,0]])
                    self.assertEqual(m.run(GATE),0)
        RESULTS["synthetic_route_restore"] = dict(cases=8,egress_after_timeout=2,
          egress_after_stock_reselection=0,ingress_remaining=2,control=list(FALLBACK),drop_mode=2)

    def test_14_missing_links_and_mute(self):
        outcomes={}
        for fault in ("input","decoder","renderer","mixer","absent_node","mute"):
            self.assertEqual(self.begin(failed=fault),(0,0))
            m=self.m
            if fault=="absent_node":
                m.w(ROUTER+0x20,ROUTER+0x20,8)
            rc=m.earc_control(FALLBACK)
            self.assertEqual(rc,0)
            if fault=="absent_node":
                self.assertNotIn("renderer",m.edges)
                self.assertNotIn("data-drop-mode",signature(m)["hdmi_properties"])
                with self.assertRaisesRegex(ValueError,"incomplete HDMI property"):
                    simulated_input(m)
                outcomes[fault]=dict(control_return=rc,acknowledged_edges=sorted(m.edges | m.ingress),
                                     dsp_changes=0)
                continue
            model=simulated_input(m)
            if fault=="mute":
                model.renderer_muted=False
            else:
                self.assertNotEqual(model.graph,63)
            with self.assertRaises(ValueError), self.tx(model) as t:
                t.prepare()
            self.assertFalse(model.log)
            outcomes[fault]=dict(control_return=rc,acknowledged_edges=sorted(m.edges | m.ingress),
                                 dsp_changes=len(model.log))
        RESULTS["simulated_route_failures"]=outcomes


    def test_15_decoder_acknowledgement(self):
        for i in (0,1):
            for dummy in (0,1):
                for reply in (0,0x700+i):
                    self.assertEqual(self.begin(i,dummy=dummy,reply=reply),(0,0))
                    m=self.m
                    self.assertEqual(m.earc_control(FALLBACK),0)
                    result=signature(m)
                    self.assertEqual(result["started"],1)
                    self.assertEqual(result["decoder_properties"],dict(codec="AC3",connect=1,
                                     **{"dummy-codec":"true" if dummy else "false"}))
                    self.assertEqual(result["decoder_uid_returned"],bool(reply))
                    self.assertEqual(result["renderer_and_mixer_requests"],bool(reply))
                    if not reply:
                        self.assertEqual(self.p.state["phase"],CLOSED)
                        self.assertEqual(result["effective_route"],result["stock_route"])
                    else:
                        self.assertEqual(self.p.state["decoder_uid"],reply)
            model=self.routed(i)
            self.m.view["decoder_uid"]+=1
            with self.assertRaisesRegex(ValueError,"ownership"),self.tx(model) as t:
                t.prepare()
            self.assertFalse(model.log)
        RESULTS["decoder_acknowledgement"] = dict(simulated_missing_uid_started_flag=1,
                     route_override_without_uid=False,dummy_values_exercised=[False,True])

    def test_16_silent_stream_and_stale_progress(self):
        # Real burst bytes and playback length. Wall times and all counters
        # below are generated for this test, never inferred from the TV log.
        model=self.routed()
        holds=0
        with self.tx(model) as t:
            t.prepare()
            for n in range(2,751):
                t.packet=DTS[(n-1)*2048:n*2048]
                now=100+n*8000//750
                answer=t.observe(now,n*512,11,n*1024,n)
                if n==750:
                    self.assertEqual(answer,Action.RESTORE)
                    self.assertTrue(t.closed)
                else:
                    self.assertEqual(answer,Action.HOLD_MUTED)
                    holds+=1
        self.assertEqual(model.values,t.original)
        self.assertTrue(model.renderer_muted)
        for unchanged in ("es_in","irq","bad_frame"):
            model=self.routed()
            self.m.view.update(es_in=4096,irq=100)
            with self.tx(model) as t:
                t.prepare()
                if unchanged=="bad_frame":
                    t.packet=AC3[:2048]
                self.assertEqual(t.observe(200,1024,11,4096 if unchanged=="es_in" else 5120,
                                            100 if unchanged=="irq" else 101),Action.RESTORE)
                self.assertTrue(t.closed)
            self.assertEqual(model.values,t.original)
        RESULTS["continuous_replay"]=dict(bursts=750,initial=1,held_muted=holds,
                restored_at_ms=8000,frames=384000,counters_and_clock="synthetic")

    def test_17_connection_order_and_hdmi_commands(self):
        requests={}
        for codec,typ,info,fields in ((48,4,0,FALLBACK),(16,3,2,(2,2,0,0,0))):
            self.assertEqual(self.begin(codec=codec,hdmi=typ,info=info),(0,0))
            m=self.m
            self.assertEqual(m.earc_control(fields),0)
            trace=[(k.split("=")[0],v) for obj,k,v in m.props if obj==m.r(INPUT+0x44)]
            self.assertEqual(trace[:2],[("drop-output-data",1),("drop",1)])
            self.assertEqual(trace[-1],("data-drop-mode",1))
            self.assertEqual(trace[6:-1],[] if codec==48 else
                             [("start",1),("drop-output-data",0),("drop",0)])
            requests[str(codec)]=trace
        RESULTS["hdmi_requests_in_order"]=requests


    def test_18_same_session_recovery(self):
        # Same synthetic devices, no CPU or driver-state reset between the
        # candidate and stock restart. Compare with a clean control run.
        cases=0
        for i in (0,1):
            for codec,typ,info,fields in ((1,2,1,(2,1,2,0,0)),(16,3,2,(2,2,0,0,0)),
                                         (17,14,2,(2,5,0,0,0))):
                self.assertEqual(self.begin(i,codec,typ,False,info=info),(0,0))
                m=self.m
                self.assertEqual(m.earc_control(fields),0)
                ref=signature(m)
                for tracked in (False,True):
                    model=self.routed(i)
                    with self.tx(model) as tx:
                        tx.prepare()
                    self.assertTrue(tx.closed and not tx.dirty)
                    self.assertEqual(model.log[6:8],[("drop",1),("start",0)])
                    m.policy=None
                    self.assertEqual(m.earc_control(FALLBACK),0)
                    self.assertFalse(m.edges)
                    self.assertEqual(m.r(INPUT+0x51,1),0)
                    if tracked:
                        # Comparison only. Run LG's input prepare on this copy.
                        m.run(INPUT_PREPARE,INPUT)
                        self.assertEqual(m.r(INPUT+0x51,1),1)
                        self.assertEqual(signature(m)["hdmi_properties"]["start"],1)
                    m.calls.clear()
                    m.props.clear()
                    self.assertEqual(m.ctl(STOP),0)
                    self.assertEqual(m.r(m.adec+10,1),0)
                    self.assertEqual(m.r(INPUT+0x51,1),0)
                    self.assertEqual(m.ingress,{"input"})
                    stopped=signature(m)["hdmi_properties"]
                    self.assertEqual(stopped,{"drop-output-data":1, "drop":1,
                                             **({"start":0} if tracked else {})})
                    m.hdmi=typ
                    m.calls.clear()
                    m.props.clear()
                    self.assertEqual((m.ctl(CODEC,codec),m.ctl(START)),(0,0))
                    m.w(DEC+0x44,info)
                    self.assertEqual(m.earc_control(fields),0)
                    self.assertEqual(m.ingress,{"input","decoder"})
                    self.assertEqual(m.edges,{"renderer","mixer"})
                    observed=signature(m)
                    # The same input stayed connected, so the first link was
                    # reused rather than requested a second time.
                    self.assertFalse(observed.pop("compressed_ingress_requests"))
                    self.assertEqual(observed,{k:v for k,v in ref.items()
                                               if k!="compressed_ingress_requests"})
                    self.assertEqual(m.run(GATE),0)
                    cases+=1
        RESULTS["same_session_recovery"]=dict(cases=cases,stock_restarts=["PCM","AC3","EAC3"],
            stop_requests_start_zero_with_driver_start=True,
            stop_requests_start_zero_without_driver_start=False,
            retained_input_link=True,actual_hardware_acknowledgements=False)


if __name__ == "__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(Cases)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        sys.exit(1)
    RESULTS["tests_passed"]=result.testsRun
    RESULTS["scope"]="Offline ARM64 branches with synthetic data, stubbed I/O and in-memory DSP model"
    RESULTS["hardware_verified"]=False
    RESULTS["deployable"]=False
    RESULTS["source_sha256_lf"]={
        name:sha256((HERE/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
        for name in ("core.c","core.h","firmware.py","lg_audio.py","policy.py","target.py",
                     "transport.py","validate.py","requirements.txt")}
    dest.write_text(json.dumps(RESULTS,indent=2)+"\n",encoding="utf-8")
    print("Saved",dest.name)
