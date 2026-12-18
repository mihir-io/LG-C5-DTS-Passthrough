"""Read-only scope check for stock C5 audio APIs, streamed in isolated Python."""
import json
import sys
import subprocess
from datetime import datetime,timezone
from pcm_interrupt import ROOT,source,ssh

READ = r"""
system_check()
base=preview()["samples"][-1]
controls=subprocess.check_output([MIXER,"-c","0","controls"],timeout=2).decode("ascii")
pairs=re.findall(r"numid=(\d+),iface=MIXER,name='([^']+)'",controls)
def names(path):
    return sorted(os.listdir(path))
d=base["decoder"].split("_")[-1]
src=base["source"].split("_")[-1]
out=base["output"].split("_")[-1]
dec=DSP+"processors/dsp0/decoderbin/"+d+"/"
dsp=DSP+"processors/dsp0/hdmi1/"+src+"/"
sink=DSP+"processors/dsp1/output_arc/"+out+"/"
def group(path):
    if not os.path.isdir(path):return None
    values=dict(files=names(path),properties=lines(path+"prop"))
    for k in ("status","lstatus"):
        if k not in values["files"]:continue
        with open(path+k,"rb") as stream:
            text=stream.read(16384).decode("ascii","replace")
        values[k]=[s.strip()[:150] for s in text.splitlines() if
            re.search(r"(decoder|uid|codec|mode|mute|format|status|drop|channel|rate|earc|non.pcm)",s,re.I)]
    return values
ctl=DSP+"processors/dsp1/outctrlbin/"+base["controller"].split("_")[-1]+"/"
gain=DSP+"processors/dsp2/gain/"+base["gain"].split("_")[-1]+"/"
def read_values(num):
    text=subprocess.check_output([MIXER,"-c","0","cget","numid="+str(num)],
                                  stdin=subprocess.DEVNULL,timeout=.3).decode("ascii")
    return [ln.strip() for ln in text.splitlines()]
levels={str(n):read_values(n) for n in (20,21,22,81,91,92)}
print(json.dumps(dict(build=BUILD,pcm=base,controls=pairs,parameters=names("/sys/module/aud/parameters"),
    audio=names(AUDIO),dsp=names(DSP),decoder=group(dec),input=group(dsp),earc=group(sink),
    controller=group(ctl),gain=group(gain),alsa=levels,end=snapshot())))
"""
if __name__=="__main__":
    if sys.argv[3:]!=["read"]:raise SystemExit("read only")
    b=source("pcm_observe.py")+READ
    v=json.loads(subprocess.check_output(ssh(sys.argv[1],sys.argv[2]),input=b.encode(),timeout=10))
    v["collected_utc"]=datetime.now(timezone.utc).isoformat()
    path=ROOT/"build"/"dts-audio-api.json"
    path.write_text(json.dumps(v,indent=2)+"\n")
    print(v["pcm"])
    print({k:v["alsa"][k][-1] for k in v["alsa"]})
    print([s for s in v["decoder"]["properties"] if "decoder-uid" in s])
    print(v["pcm"]["graph"]==v["end"]["graph"])
