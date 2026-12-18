"""Verify profile restoration even when the TV has no HDMI input audio."""
from core_peer import check,stamp,subprocess,sys,json,ssh,status
from live_core import safe_input
from vlc_package import bundle,OUT
import re
def run(pipe,pin,tag):
    check(re.fullmatch("[a-z0-9-]{1,16}",tag),"tag")
    text=bundle(False).decode().split('notify("base",preflight())')[0]+'''
system_check()
print(json.dumps(dict(now=CLOCK(),absent=audio_absent(),before=profile_snapshot(ORIGINAL),
     ram_clear=not any(k.startswith("c5-core-") for k in os.listdir("/tmp")),row=read_state())))
'''
    b=json.loads((OUT/"resident-pre.json").read_text())
    rec=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode(),timeout=18))
    rec.update(utc=stamp(),onn=status(),input=safe_input())
    rec["identical"]=rec["before"]==b["before"] and rec["input"]==b["input"]
    print({k:v for k,v in rec.items() if k not in ("input","before")})
    print("Differences:",[k for k,v in b["before"].items() if v!=rec["before"].get(k)])
    with (OUT/("resident-stock-"+tag+".json")).open("x") as f:json.dump(rec,f,indent=2)
    check(rec["absent"] and rec["ram_clear"] and rec["identical"],"not fully restored")
if __name__=="__main__":run(*sys.argv[1:])
