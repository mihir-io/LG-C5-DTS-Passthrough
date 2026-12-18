"""Read only audio audit times, counts and state after a declined start."""
from core_peer import ssh,subprocess,json,sys,check
from cue_video import OUT
def run(pipe,pin,name):
    check(name=="sync-02","recent attempt")
    probe=r'''
import json,time,os,re,subprocess
now=time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000
lines=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace").splitlines()
rows=[]
for line in lines:
    match=re.match(r"^\[\s*(\d+)\.(\d{6})\]\s+earc_route: (.*)",line)
    if not match:continue
    ts=int(match[1])*1000000+int(match[2])
    what=match[3].strip()
    rows.append((ts, next((title for title in ("decoded LG layout","hdmi gate stock","hdmi adec1 codec","output3 type","initial eARC","audit complete; unloading","unloaded","DTS passthrough active") if what.startswith(title)),"other")))
print(json.dumps(dict(now=now,driver=os.path.isdir("/sys/module/earc_route"),count=len(rows),
    first=rows[:1],last=rows[-1:],recent=[r for r in rows if r[1]!="other"][-21:])))
'''
    data=json.loads(subprocess.check_output(ssh(pipe,pin),input=probe.encode(),timeout=9))
    (OUT/"sync-02-check.json").write_text(json.dumps(data,indent=2)+"\n")
    print(data)
if __name__=="__main__":run(*sys.argv[1:])
