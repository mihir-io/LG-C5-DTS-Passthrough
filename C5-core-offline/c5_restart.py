"""One authorized normal reboot of this boot of the C5, followed by
read-only probes. No force option, configuration change or startup job."""
import json,subprocess,sys
from pcm_interrupt import ROOT,source,ssh
from datetime import datetime,timezone
o=ROOT/"build/dolby-peer"
mode=sys.argv[3]
code=source("pcm_observe.py").split("def graph():")[0]+"""
system_check()
before=CLOCK()
boot=hashlib.sha256(raw("/proc/sys/kernel/random/boot_id")).hexdigest()
def status():
    print(json.dumps(dict(boot=boot,uptime_us=before)),flush=True)
"""
if mode=="restart":
    if (o/"restart.json").exists():raise ValueError("already requested")
    code+="""
require(8500000000<before<10400000000,"previous boot changed")
require(not os.path.exists("/sys/module/earc_route"),"unexpected module")
require(os.path.exists("/proc/12807") and os.path.exists("/proc/12840")
        and all(lines("/proc/"+pid+"/wchan")[0]=="ml_show" for pid in ("12807","12840")),
        "blocked state changed")
status()
subprocess.run(["/bin/systemctl","--no-block","reboot"],stdin=subprocess.DEVNULL,check=True,timeout=6)
"""
elif mode=="probe":code+="\nstatus()\n"
else:raise ValueError("mode")
p=subprocess.run(ssh(*sys.argv[1:3]),input=code.encode("ascii"),stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,timeout=15)
if not p.stdout.strip():
    print(p.returncode,p.stderr.decode("utf-8","replace")[-230:])
    raise SystemExit(1)
v=json.loads(p.stdout)
v.update(utc=datetime.now(timezone.utc).isoformat(),exit=p.returncode)
if mode=="probe":
    v["changed"]=json.loads((o/"restart.json").read_text())["boot"]!=v["boot"]
print(mode,{k:y for k,y in v.items() if k!="boot"})
if p.stderr:print(p.stderr.decode("utf-8","replace")[-185:])
(o/(mode+".json")).write_text(json.dumps(v)+"\n",encoding="ascii")
