"""Read-only C5 HDMI diagnostics. Omit DSP property calls."""
from core_peer import source,ssh,sys,json,subprocess
from pathlib import Path
s=source("pcm_observe.py")+source("card_stock.py")+source("profile_read.py")+"""
system_check()
a=lines(AUDIO+"sndout")
keys=["Open","Connect","Start","AdecPortNum","UserCodec","CurCodec","SrcCodec","SrcChannel","SrcSamplingRate","Mute","OutputCodec"]
def decoder(n):
    return [x for x in lines(AUDIO+"adec.p"+str(n)) if x.split("=")[0] in keys]
arc=a[a.index("[ARC]"):a.index("[BLUETOOTH]")]
log=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace").splitlines()
err=[l[:185] for l in log if re.search(r"blocked for more|(?:aud_|[aA]udio|[iI][mM][cC]|hdmi1|adec|earc).*(?:[tT]ime.?out|ERROR|fault|fail|hang|stall|[sS]top [dD]ecoder|no codec|codec set|failed to)",l,re.I)]
tasks=[]
for n in os.listdir("/proc"):
    if not n.isdigit():continue
    try:
        name=lines("/proc/"+n+"/comm")[0]
        if name not in ("python3","amixer","audiod","arccontroller"):continue
        state=next(s for s in lines("/proc/"+n+"/status") if s.startswith("State:"))
        tasks.append([n,name,state,lines("/proc/"+n+"/wchan")[0]])
    except (OSError,StopIteration):pass
print(json.dumps(dict(tasks=tasks,errors=err[-10:])),flush=True)
print(json.dumps(dict(when=CLOCK(),stock=audio_absent(),hdmi=fields(lines(AUDIO+"hdmi"),["Codec","AudioData","SamplingRate","HDMIConnected"]),
         a0=decoder(0),a1=decoder(1),arc=arc[:40],log=audio_events()[-4:])),flush=True)
"""
u,o=map(json.loads,subprocess.check_output(ssh(*sys.argv[1:3]),input=s.encode("ascii"),timeout=9).splitlines())
o.update(u)
print(o)
(Path("build/dolby-peer")/("check-%d.json"%o["when"])).write_text(json.dumps(o,indent=2)+"\n")
