"""Quiet HDMI return check. No requirement for active PCM, no graph reads."""
from vlc_package import bundle,OUT
from core_peer import status,stamp,ssh,subprocess,json,check,sys,LINK
from live_core import safe_input
def run(pipe,pin,tag):
    check(tag in ("ma-01","ma-02","ma-03","ma-04"),"id")
    text=bundle(False).decode().split('notify("base",preflight())')[0]
    text+="""
system_check()
r=dict(driver_absent=audio_absent(),ram=not any(s.startswith("c5-core-") for s in os.listdir("/tmp")),
       profile=profile_snapshot(ORIGINAL),flags=int(raw("/proc/sys/kernel/tainted")),samples=[])
for i in range(4):
    r["samples"].append(read_state())
    time.sleep(.23)
print(json.dumps(r))
"""
    data=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode(),timeout=12))
    prev=json.loads((OUT/("dts-"+tag+".json")).read_text())
    data.update(time=stamp(),onn=status(),link=safe_input()==LINK,
                identical=data["profile"]==prev["base"]["before"])
    print({k:v for k,v in data.items() if k!="profile"})
    (OUT/(tag+"-return.json")).write_text(json.dumps(data,indent=2)+"\n")
if __name__=="__main__":run(*sys.argv[1:])
