"""Host for the read-only HDMI profile and final PCM check."""
import json,subprocess,sys
from pcm_interrupt import ROOT,ssh,source
from route_drop import stamp
READ=r'''
system_check()
require(audio_absent(),"extension present")
for q in ("/proc/lgtv-driver","/proc/lgtv-driver/hdmi","/sys/class",
          "/usr/share/luna-service2/services.d","/usr/share/luna-service2/roles.d",
          "/var/lib","/var/lib/configd","/var/config","/sys/class/hdmi"):
    if os.path.isdir(q):
        print(q,[n for n in os.listdir(q) if re.search("hdmi|arccontroller|configd|edid|arc[.]|extinput",n,re.I)][:25])
for q in ("/proc/lgtv-driver/hdmi","/sys/class/hdmi","/var/lib/configd"):
    if os.path.isdir(q):print(q,os.listdir(q)[:32])
print("tools",[(n,os.path.exists(n)) for n in ("/sbin/rmmod","/usr/sbin/rmmod","/usr/bin/script","/bin/systemctl","/usr/bin/luna-send","/usr/bin/timeout")])
print("profile",subprocess.check_output(["/usr/bin/timeout","6","/usr/bin/script","-q","-e","-c","/usr/bin/luna-send -w 4000 -n 1 luna://com.webos.service.config/getConfigs '"+json.dumps({"configNames":["tv.model.edidType"]})+"'","/dev/null"],timeout=8).strip())
print("stock",preview()["samples"][-1])
'''
if __name__=="__main__":
    which=sys.argv[3]
    code=source("pcm_observe.py")+source("card_stock.py")
    if which=="audio-history":
        code+="""
system_check()
require(audio_absent(),"driver not absent")
import shutil
pat=re.compile(r"earc_route: (hd status codec=|unloaded|pass match |HDMI start enabled|HDMI DTS bypass |HDMI type )|audio_hal_earc_set_output_format|_cb_output_status")
v={}
def collect(name,buf):
    rows=buf.decode("ascii","replace").splitlines()
    v[name]=[s[-220:] for s in rows if pat.search(s) and re.search(r"\\b75[234]\\d[.]\\d+",s)][-25:]
path=shutil.which("journalctl")
if path:
    result=subprocess.run([path,"-b","-k","--no-pager","-n","14000","-o","short-monotonic"],
                     stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=7)
    collect("journal",result.stdout)
for name in ("messages","messages.0","kern.log","syslog"):
    p="/var/log/"+name
    if not os.path.isfile(p):continue
    with open(p,"rb") as fp:
        fp.seek(max(0,os.fstat(fp.fileno()).st_size-3000000))
        collect(name,fp.read(3000000))
print(json.dumps(v))
"""
    elif which=="log":
        code+=source("profile_read.py")+"""
system_check()
buf=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace")
events=[s[-220:] for s in buf.splitlines() if re.search(r"earc_route: (DTS gate restored result=|hd status codec=|unloaded|pass match|HDMI start enabled|HDMI DTS bypass)|audio_hal_earc_set_output_format|_cb_output_status",s)]
print(json.dumps(dict(log=events[-20:],absent=audio_absent(),profile=profile(),bit=cget(81)[5])))
"""
    elif which=="profile":code+=READ
    elif which=="services":code+=source("profile_read.py")+"\nprint(json.dumps(info()))\n"
    elif which=="final":
        code+=source("profile_read.py")+"\nprint(json.dumps(fresh_status()))\n"
    else:raise ValueError(which)
    msg=subprocess.check_output(ssh(*sys.argv[1:3]),input=code.encode("ascii"),timeout=24)
    if which=="audio-history":
        (ROOT/"build/core-peer/long-history.json").write_bytes(msg)
        print(msg.decode("ascii","replace")[:1500])
    elif which=="log":
        (ROOT/"build/core-peer/long-log.json").write_bytes(msg)
        print(msg.decode("ascii","replace"))
    elif which=="final":
        d=json.loads(msg)
        d["utc"]=stamp()
        print(d["audio_events"][-12:])
        print("Absent, RAM clear, stock PCM reads, flags",d["audio_absent"],d["ram_clear"],len(d["pcm"]),d["taint"])
        (ROOT/"build/core-peer"/("check-"+d["utc"][11:19].replace(":","")+".json")).write_text(json.dumps(d,indent=2)+"\n")
    else:print(msg.decode("ascii","replace")[:3100])
