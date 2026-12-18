"""Exercise the complete Python stream with real Linux process scheduling.

PC only. All simulated driver files and the fixed mixer executable are
replaced in memory before the stream runs. No audio device or SSH is used.
"""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

from pcm_bundle import bundle

ROOT = Path(__file__).resolve().parent
READS = json.loads((ROOT/"c5-pcm-readback.json").read_text())
ROW = READS["pcm"]["samples"][0]
TOKEN = "--receiver-muted-source-idle-pcm-pulse"


def verify(ok, msg):
    if not ok:
        raise ValueError(msg)


def virtual_graph():
    nodes = [ROW["source"], "input_queue_02170002", "bypass_02160001",
             "gluepw_02110002", "shared_buf_0000000000000001", "gluepr_04100002",
             "queue_04180001", "lipsync_04230004", "delay_041c0001", ROW["gain"],
             "bypass_04160001", "gluepw_04110007", "shared_buf_0000000000000002",
             "gluepr_03100007", "queue_03180001", ROW["controller"], ROW["output"]]
    def link(a, b, p):
        if a.startswith("shared_buf"):
            return a + " -> " + b + "_in [style=dotted];"
        if b.startswith("shared_buf"):
            return a + "_out -> " + b + " [style=dotted];"
        return a + "_0000000000000000_out%d -> " % p + b + "_0000000000000000_in0;"
    edges = [link(a, b, int(i == 0)) for i, (a, b) in enumerate(zip(nodes, nodes[1:]))]
    edges += [link(nodes[0], "input_queue_02170001", 0),
              link("input_queue_02170001", ROW["decoder"], 0),
              link("outctrlbin_032e0001", "output_hp_03260001", 0)]
    return "\n".join(edges)


class Fixture:
    def __init__(self, case):
        self.case = case
        self.bit = self.ctl = 0
        self.attempts = []
        self.parent = os.getpid()
        self.active = False
        self.graph = virtual_graph()

    def read(self, path, mode):
        verify(mode == "rb", "unplanned access")
        if path == "/sys/kernel/notes":
            return io.BytesIO(bytes.fromhex(READS["pcm"]["build"]))
        if path.endswith("/audio_imc_sync_timeout"):
            value = "5"
        elif path.endswith("/hdmi"):
            value = "HDMIConnected=1\nAudioData=1\nCodec=PCM\nSamplingRate=48000"
            if self.case == "idle":
                value = "\n".join(READS["stopped"]["hdmi"])
        elif path.endswith("/adec.p1"):
            value = ("Open=1\nConnect=HDMI_PORT3\nStart=1\nAdecPortNum=1\nUserCodec=PCM\n"
                     "CurCodec=PCM\nSrcCodec=PCM\nSrcChannel=2\nSrcSamplingRate=48000\n"
                     "Mute=0\nOutputCodec=PCM")
        elif path.endswith("/dot_block_connection"):
            value = ("input_1_out100 -> decoder_1_in100\n"
                     "decoder_1_out100 -> renderer_1_in100\n"
                     "renderer_1_out100 -> mixer_0_in100\n"
                     "mixer_0_out100 -> output_3_in0")
        elif path.endswith("/dot_module_connection"):
            value = self.graph
            if self.case == "owner" and self.bit and os.getpid() == self.parent:
                value = value.replace("032e0002", "032e0003")
        elif path.endswith("/sndout"):
            fmt = "Set_type=2\nCodec_type=1\nChannel_num=2\nSample_rate=0\nMix_option=0\nUnderflow=19\n"
            value = ("[ARC]\nOpen=1\nConnect=1\nOutputCodec=Pass-Through\nMute=%d\n" % self.bit +
                     fmt + "[EARC]\nEArcOnOff=On\n" + fmt + "[BLUETOOTH]\n[Misc]\n"
                     "ConnectedAdec=1\nMainAudioOutput=ADEC1\nMainAudioPort=1")
        elif path.endswith("hdmi1/021c0001/prop"):
            value = ("hdmi-port=(int)3\nsampling-freq=(int)48000\nstart=(int)1\n"
                     "mode=(int)0\ncodec=(int)0\ndrop=(bool)false\ndrop-output-data=(bool)false")
        elif path.endswith("gain/041b0001/prop"):
            value = "mute-input=(bool)false\nmute-output=(bool)false"
        elif path.endswith("output_arc/03240001/prop"):
            value = "output-channels=(int)2\nunderflow-count=(int)19\ndrop-output-data=(bool)false"
        elif path.endswith("outctrlbin/032e0002/prop"):
            if self.case == "late" and os.getpid() != self.parent:
                time.sleep(.65)
            value = "mute-output=(bool)%s\ndrop-output-data=(bool)false" % ("true" if self.ctl else "false")
        else:
            raise ValueError("unexpected path " + path)
        return io.BytesIO(value.encode())

    def query(self, cmd, **kw):
        verify(cmd[:4] == ["/usr/bin/amixer","-c","0","cget"] and len(cmd)==5, "query")
        v = list(ROW["mixer"])
        v[5] = self.bit
        n = int(cmd[-1].split("=")[1])
        title, values = {81:("Mute Output", v), 91:("Sndout EARC OnOff", [1]),
                         92:("Sndout EARC Outputtype", ROW["pcm"])}[n]
        return ("numid=%d,iface=MIXER,name='%s'\n" % (n, title) +
                " ; type=INTEGER,access=rw------,values=%d,min=0,max=16777215,step=0\n" % len(values) +
                " : values=" + ",".join(map(str,values))+"\n").encode()

    def setting(self, cmd, **kw):
        verify(os.getpid() == self.parent, "child attempted a write")
        bit = int(not self.attempts)
        verify(cmd == ["/usr/bin/amixer", "-q", "-c", "0", "cset", "numid=81",
                       "32,"+str(bit)+",0"*12], "unexpected control")
        self.attempts.append(bit)
        self.bit = bit
        if self.case != "reject":
            self.ctl = bit
        if bit and self.case == "terminal":
            verify(signal.getsignal(signal.SIGHUP) == signal.SIG_IGN, "HUP disposition")
            signal.raise_signal(signal.SIGHUP)  # Only this test process on the PC.


def run(case):
    mode = "preview" if case == "preview" else "pulse"
    fixture = Fixture(case)
    stream = bundle(mode)
    cmd = ["-"] if case in ("preview","no token") else ["-",TOKEN]
    buffer = io.StringIO()
    kernel = SimpleNamespace(release="5.4.268-329.ptl4tv.5", sysname="Linux")
    rc = 0
    with patch("builtins.open", side_effect=fixture.read), \
         patch.object(os, "uname", return_value=kernel), patch.object(os, "geteuid", return_value=0), \
         patch.object(sys, "argv", cmd), contextlib.redirect_stdout(buffer), \
         patch.object(subprocess, "check_output", side_effect=fixture.query), \
         patch.object(subprocess, "run", side_effect=fixture.setting):
        try:
            exec(compile(stream,"<local simulated stream>","exec"), {})
        except SystemExit as exc:
            rc = exc.code
        except ValueError as exc:
            if case != "no token" or str(exc) != "attended rehearsal only":
                raise
            verify(not fixture.attempts, "unexpected action")
            return dict(case=case, refused=True)
    while True:
        try:
            os.waitpid(-1, 0)  # Only our diagnostic children.
        except ChildProcessError:
            break
    result = json.loads(buffer.getvalue())
    if case == "preview":
        normal, late = result["runs"]
        verify(not fixture.attempts and len(normal["observer"]["rows"]) == 3 and
               late["observer"].get("error") == "observer deadline", "bad preview")
        return dict(case=case, read_only=True, elapsed_us=late["check_finished_us"])
    target = {"ok":"software pulse verified", "idle":"declined", "terminal":"software pulse verified",
              "owner":"unresolved", "late":"interrupted", "reject":"interrupted"}[case]
    attempts = {"idle":[], "owner":[1]}.get(case, [1,0])
    verify(rc == int(target != "software pulse verified") and result["outcome"] == target and
           fixture.attempts == attempts and not result["physical_silence_verified"],
           str((case, rc, result)))
    return dict(case=case, attempts=fixture.attempts, outcome=target, back=result["baseline_back"],
                observed_us=result.get("observer", {}).get("elapsed_us"))


if __name__ == "__main__":
    cases = [run(c) for c in ("no token","preview","idle","ok","terminal","late","reject","owner")]
    results = dict(scope="Local Linux, real fork/pipe/timers, simulated files and mixer only",
                   cases=cases,
                   streams={m:hashlib.sha256(bundle(m).encode()).hexdigest() for m in ("preview","pulse")})
    path = ROOT/"build"/"pcm-process.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(results,indent=2)+"\n")
    print(json.dumps(results))
