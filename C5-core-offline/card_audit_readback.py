"""Read the audio fields of the completed diagnostic. No module execution.
Filter on the TV. No kernel addresses and no unrelated messages are returned.
"""
from datetime import datetime, timezone
import json
import subprocess
import sys
from pcm_interrupt import ROOT, source, ssh

AUDIO_ONLY=r"""
system_check()
require(audio_absent(),"unexpected module")
report=dict(build=BUILD,no_extension=True,ram_clear=not any(
    n.startswith(("c5-audio-check-","c5-audio-read-")) for n in os.listdir("/tmp")))
out=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2)
rows=[s.split("earc_route: ",1)[1].strip() for s in out.decode("ascii","replace").splitlines()
      if "earc_route: " in s]
report["records"]=len(rows)
report["complete"]=rows.count("audit complete; unloading")==1 and rows[-1:]==["audit complete; unloading"]
def nums(expr):
    items=[m.groups() for row in rows for m in [re.fullmatch(expr,row)] if m]
    return [int(v) for v in items[0]] if len(items)==1 else None
report["stock_gate"]=sum(s.startswith("hdmi gate stock(returns 0) ") for s in rows)==1
report["clock"]=nums(r"clock3 ready=(\d+) enabled=(\d+) arc-callback=(\d+) result=(-?\d+) rate=(\d+) channels=(\d+) flag=(\d+)")
report["output"]=nums(r"output3 type=(\d+) codec=(\d+) channels=(\d+) rate=(\d+) acmod=(\d+) flag=(\d+) on=(\d+) edge=(-?\d+) .+")
report["status_bound"]=nums(r"hdmi cb_output_status=.+ bound=(\d+) hd-supported=.+")
report["label_count"]=nums(r"hdmi cb name-load=.+ entries=(\d+)")
for i in (0,1):
    report["decoder"+str(i)]=nums(r"hdmi adec%d codec@\w+=(\d+) open@\w+=(\d+) started@\w+=(\d+)"%i)
    report["renderer"+str(i)]=nums(r"renderer%d .+ bypass-pipeline=(\d+) pcm-bypass=(\d+)"%i)
report["format"]=nums(r"initial eARC nonpcm=(\d+) rate=(\d+) channels=(\d+) acmod=(\d+) mode=(\d+) .+")
cs2=[int(m[1],16) for s in rows for m in [re.fullmatch(r"initial eARC .* CS2=([a-fA-F0-9]{8})",s)] if m]
report["mute_shadow"]=(cs2[0]>>18)&1 if len(cs2)==1 else None
print(json.dumps(report))
"""

def collect(pipe,pin):
    text=source("pcm_observe.py")+source("card_stock.py")+AUDIO_ONLY
    v=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode("ascii"),timeout=10))
    v["read_utc"]=datetime.now(timezone.utc).isoformat()
    print(v)
    (ROOT/"build/c5-card/audit-readback.json").write_text(json.dumps(v,indent=2)+"\n",encoding="ascii")

if __name__=="__main__":
    if sys.argv[3:]!=["readback"]:raise SystemExit("readback only")
    collect(*sys.argv[1:3])
