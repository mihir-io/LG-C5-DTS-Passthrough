"""Check only the retained boot log for the saved C5 audio session intervals.
No driver control or writes on the TV. Never return raw kernel log messages."""
from core_peer import source,stamp,json,sys,ssh,subprocess
from cue_video import OUT
from pathlib import Path
HERE=Path(__file__).resolve().parent

def intervals():
    def saved(label):
        return json.loads((HERE/(label+".json")).read_text())
    old=saved("vlc-ma-live")
    new=saved("sound-recovery-live")
    entries={"early_input":old["first"]["trial"],"early_optical":old["optical"]["trial"],
             "input":saved("input-switch-live")["session"],"early_auto":new["first_auto_session"],
             "settings":new["session"]}
    return {k:[e["core"]["driver"]["window"],e["core"]["driver"]["stopped_us"]] for k,e in entries.items()}

def inspect(pipe,pin):
    program=source("vlc_observe.py").split("def audio_log(")[0]+"\nwindows="+repr(intervals())+r'''
data=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace")
v=dict(now=NOW(),sample=read_state(),driver=os.path.isdir("/sys/module/earc_route"),
       tmp=any(k.startswith("c5-core-") for k in os.listdir("/tmp")),
       flags=int(open("/proc/sys/kernel/tainted").read()),first=None,last=None,
       counts={k:dict(fault=0,warning=0,unload=0,restored=0,hd=0) for k in windows})
for ln in data.splitlines():
    m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",ln)
    if not m:continue
    t=int(m[1])*1000000+int(m[2])
    if v["first"] is None:v["first"]=t
    v["last"]=t
    for key,(a,b) in windows.items():
        if not a<=t<=b:continue
        c=v["counts"][key]
        if re.search(r"Kernel panic|Oops:|BUG:|Unable to handle kernel|Internal error:|hung task|blocked for more than|soft lockup",ln,re.I):c["fault"]+=1
        if "earc_route:" in ln:
            if re.search(r"error|fail|refus|warning|unexpected",ln,re.I):c["warning"]+=1
            if "earc_route: unloaded" in ln:c["unload"]+=1
            if "earc_route: DTS gate restored result=0" in ln:c["restored"]+=1
            if "hd status codec=7" in ln and ": accepted" in ln:c["hd"]+=1
print(json.dumps(v))
'''
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=program.encode("ascii"),timeout=10))
    r["utc"]=stamp()
    print(r)
    with (OUT/"route-health.json").open("x") as f:json.dump(r,f,indent=2)
if __name__=="__main__":
    if sys.argv[3:]!=["check"]:raise ValueError("check only")
    inspect(*sys.argv[1:3])
