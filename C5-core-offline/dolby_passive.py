"""Read-only summary for a stalled format transition. No mixer, module graph,
property, control or service requests. Report only blocked audio stack names."""
from core_peer import source,ssh,sys,json,subprocess
from pathlib import Path
s=source("pcm_observe.py").split("def graph():")[0]+"""
system_check()
def field(path,keys):
    return fields(lines(AUDIO+path),keys.split())
a=lines(AUDIO+"sndout")
tasks=[]
for pid in ("12807","12821","12840","11423"):
    d="/proc/"+pid
    if not os.path.isdir(d):continue
    try:
        name=lines(d+"/comm")[0]
        for tid in os.listdir(d+"/task"):
            t=d+"/task/"+tid
            state=next(s.split()[1] for s in lines(t+"/status") if s.startswith("State:"))
            if state not in ("D","Z"):continue
            rec=dict(name=name,tid=tid,state=state,wait=lines(t+"/wchan")[0])
            tasks.append(rec)
            if state=="D":
                try:rec["stack"]=[m[1] for l in lines(t+"/stack")
                    for m in [re.search(r" ([a-zA-Z0-9_]+)[+]",l)] if m][:9]
                except (OSError,ValueError):pass
                if name=="python3":
                    rec["audio_paths"]=[]
                    for n in os.listdir(d+"/fd"):
                        try:
                            target=os.readlink(d+"/fd/"+n)
                            if target.startswith("/proc/aaudio/"):rec["audio_paths"].append(target)
                        except OSError:pass
    except (OSError,ValueError,StopIteration):pass
buf=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=2).decode("ascii","replace")
ev=[s[-188:] for s in buf.splitlines() if re.search(r"^\\[\\s*834[89][.]",s) and
    re.search("alsa_decoder|_cb_output_status|earc_set|mixer_set|imc.*timeout|hdmi.*[aA]udio|aud_(input|output)",s)]
print(json.dumps(dict(when=CLOCK(),hdmi=field("hdmi","Codec SamplingRate HDMIConnected AudioData"),
    decoder=field("adec.p1","Start CurCodec UserCodec Mute SrcSamplingRate Connect"),
    earc=fields(a[a.index("[EARC]"):a.index("[BLUETOOTH]")],["EArcOnOff","Underflow"]+list(KEYS)),
    tasks=tasks,events=ev[-12:])))
"""
o=json.loads(subprocess.check_output(ssh(*sys.argv[1:3]),input=s.encode("ascii"),timeout=8))
print(o)
(Path("build/dolby-peer")/("status-%d.json"%o["when"])).write_text(json.dumps(o,indent=2)+"\n")
