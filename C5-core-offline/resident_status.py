"""Read-only HDMI signal and audio task check, without reading the audio graph."""
from core_peer import ssh,source,sys,subprocess,check,stamp,json
from cue_video import OUT
import re
def observe(pipe,pin,name):
    check(re.fullmatch("[a-z0-9-]{2,20}",name),"snapshot id")
    text=source("vlc_observe.py").split("def audio_log(")[0]+r'''
import glob
def sample():
    link={}
    with open("/proc/lgtv-driver/hdmi_status/hdmi.p3",encoding="ascii",errors="replace") as f:
        for line in f:
            k,sep,v=line.strip().partition(":")
            if sep and re.search("audio|aud_|^link_(hpd|video_width|video_height|5v|cts|n$|mute)",k,re.I):
                link[k]=v[:42]
    stalls=[]
    for path in glob.glob("/proc/[0-9]*/task/[0-9]*/status"):
        try:
            with open(path) as f:
                data=f.read(4096)
        except OSError:continue
        if re.search(r"State:\s+D",data):
            name=data.splitlines()[0].split()[-1]
            if re.search("hdmi|audio|alsa|adec|aud_|earc",name,re.I):
                changes=re.findall(r"ctxt_switches:\s+(\d+)",data)
                stalls.append([name[:16],sum(map(int,changes))])
    return dict(row=read_state(),hdmi=values("hdmi"),link=link,audio_waits=stalls)
r=dict(samples=[sample()],loaded=os.path.isdir("/sys/module/earc_route"),
       ram_clear=not any(d.startswith("c5-core-") for d in os.listdir("/tmp")),
       flags=int(open("/proc/sys/kernel/tainted").read()))
time.sleep(.75)
r["samples"].append(sample())
lines=subprocess.check_output(["dmesg"],timeout=2).decode("ascii","replace").splitlines()
r["audio_faults"]=sum(1 for s in lines if re.search(r"BUG:|Kernel panic|Oops:|blocked for more than|Unable to handle kernel",s))
r["output"]=[s[-96:] for s in lines if "audio_hal_earc_set_output_format" in s][-4:]
print(json.dumps(r))
'''
    r=json.loads(subprocess.check_output(ssh(pipe,pin),input=text.encode(),timeout=14))
    r['utc']=stamp()
    print(r)
    with (OUT/("resident-status-"+name+".json")).open("x") as out:json.dump(r,out,indent=2)
if __name__=="__main__":observe(*sys.argv[1:])
