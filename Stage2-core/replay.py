"""Replay the Stage 2 decisions using local evidence only. No network or device access."""
from pathlib import Path
from collections import Counter
import csv
import hashlib
import json
import struct

here = Path(__file__).resolve().parent
data = json.loads((here.parent / "C5-Stage-2-evidence.json").read_text(encoding="utf-8"))
with (here / "measurements.csv").open(encoding="utf-8", newline="") as f:
    rows = list(csv.DictReader(f))

def check(condition, why):
    if not condition:
        raise ValueError(why)

for profile in data["sourceProfiles"]:
    edid = bytes.fromhex(profile["raw"])
    check(len(edid) == 256 and all(sum(edid[i:i+128]) % 256 == 0 for i in (0, 128)), "EDID")
    check(hashlib.sha256(edid).hexdigest() == profile["sha256"], "EDID hash")
stock, trial = [p["sha256"] for p in data["sourceProfiles"]]
runs = {}
for name, key in [("DTS_off", "dtsOff"), ("DTS_on", "dtsOn"), ("AC3_control", "control")]:
    run = data[key]
    samples = [v for v in rows if v["run"] == name]
    runs[name] = samples
    check([int(v["sample"]) for v in samples] == list(range(run["sampleCount"])), name + " sample sequence")
    check(all(None not in r and None not in r.values() for r in samples), "CSV row")
    check(run["dbHashMatch"], name + " configuration")
    print(name, dict(Counter(v["hdmi_codec"] for v in samples)))
    if key == "control":
        continue
    check(run["comparisonPassed"] and not run["exportDifferences"] and run["temporaryFilesAndUnitsRemoved"], name+" recovery")
    check(run["pre"]["portsSha"] == run["recovered"]["portsSha"], "all four EDIDs")
    check(run["pre"]["portsSha"][0] == stock and run["temporaryPort1"]["sha"] == trial, "port 1")
    for view in (run["pre"],run["recovered"]):
        check([view[k] for k in ("selected","arc","config","hdmi","route","earc","alsa92")] ==
              ["1","eARC","TrueHD","PCM","Pass-Through","On","2,1,2,0,0"], "stock route")
    check(any("DONE writes=750 head=384000" in v and "underruns=0" in v for v in run["player"]), "Onn completion")

check(all(v["hdmi_codec"] in ("NO_AUDIO","PCM") for v in runs["DTS_off"]), "format off")
check(any("type:7 rate:3" in t for t in data["dtsOn"]["hdmiTransmitter"]), "DTS transmitter")
check(all("type:1 rate:3" in t for t in data["dtsOff"]["hdmiTransmitter"]), "PCM transmitter")
log = data["dtsOn"]["kernelAudio"]
check(sum("codec 48 (DTS) is not suppported" in t for t in log) == 2, "DTS refusal")
check(sum("audio decoder codec is not setted" in t for t in log) == 2, "start failure")
dts = [v for v in runs["DTS_on"] if v["hdmi_codec"]=="DTS"]
check([int(r["sample"]) for r in dts] == list(range(43,51)) + list(range(52,79)), "DTS windows")
for r in dts:
    keys = "audio_data hdmi_hz adec_id adec_connected_to adec_started adec_current dsp_started dsp_port dsp_es_type dsp_es_in_bytes dsp_es_out_bytes dsp_drop arc_output earc_on earc_alsa92".split()
    check([r[k] for k in keys] == "1 48000 1 HDMI_PORT3 0 UNKNOWN 0 3 0 0 0 1 PCM On 2,1,0,0,1".split(), "blocked route")
ac3 = [v for v in runs["AC3_control"] if v["hdmi_codec"]=="AC3"]
check(len(ac3)==15 and any("_cb_output_status" in v and "ARC ac3" in v for v in data["control"]["kernelAudio"]), "AC-3 status")
for r in ac3:
    keys = "adec_id adec_started adec_current dsp_started dsp_mode dsp_es_type arc_output earc_on earc_alsa92".split()
    check([r[k] for k in keys] == "1 1 AC3 1 1 1 Pass-Through On 2,2,0,0,0".split(), "control route")
counts = [int(v["dsp_es_in_bytes"]) for v in ac3]
check(all(b > a for a,b in zip(counts, counts[1:])), "AC-3 input progress")
check(runs["AC3_control"][-1]["hdmi_codec"]=="PCM" and runs["AC3_control"][-1]["earc_alsa92"]=="2,1,2,0,0", "PCM recovery")
check(data["onnCleanup"] == ["ONN_CLEAN","3","5,6,14"] and data["control"]["cleanup"] == ["CONTROL_CLEAN","STOCK","3","5,6,14"], "Onn cleanup")
raw = (here / "control/silent.ac3").read_bytes()
iec = (here / "control/ac3.iec").read_bytes()
check(hashlib.sha256(iec).hexdigest()==data["control"]["fixture"][-1] and len(raw)==250*1792, "control hash")
for i in range(250):
    f = raw[i*1792:i*1792+1792]
    b = iec[i*6144:i*6144+6144]
    check(struct.unpack("<4H",b[:8])==(0xf872,0x4e1f,1,14336) and f[::2]==b[9:1800:2] and f[1::2]==b[8:1800:2] and not any(b[1800:]), "control burst")
print("PASS",len(rows),"observations. DTS reached HDMI and was rejected by ADEC. AC-3 control passed. Recovery verified.")
