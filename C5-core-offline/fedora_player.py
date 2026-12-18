"""Finite direct ALSA playback to the LG only. Received as a program on stdin."""
import sys,subprocess,time,os,re,base64,zlib,hashlib,threading,select,json
from pathlib import Path
def must(ok,why):
    if not ok:raise ValueError(why)
def msg(label,value):print(json.dumps([label,value],separators=(",",":")),flush=True)
def run(*args):return subprocess.check_output(args,timeout=2,stderr=subprocess.DEVNULL).decode().strip()
def aes():
    v=run("amixer","-c2","cget","numid=4")
    return [int(x,16) for x in re.findall(r"AES\d=0x([a-fA-F0-9]+)",v)]
def link():
    return hashlib.sha256(Path("/sys/class/drm/card1-HDMI-A-1/edid").read_bytes()).hexdigest()
def default():return run("pactl","get-default-sink")
def read_pcm(x):return Path("/proc/asound/card2/pcm3p/sub0/"+x).read_text()
def device():
    eld=Path("/proc/asound/card2/eld#0.0").read_text()
    must("LG TV SSCR2" in eld and re.search(r"eld_valid\s+1",eld) and
         "RX-V571" in Path("/proc/asound/card0/eld#0.3").read_text(),"endpoint")
    must(link()==EDID and "hdmi:CARD=HDMI_1,DEV=0\n    HDA ATI HDMI, LG TV SSCR2" in run("aplay","-L"),"LG EDID or ALSA ID")
    if CODEC!="PCM":
        must("] DTS\n" in eld and "] DTS-HD" in eld,"no DTS descriptors")
    must(read_pcm("status").strip()=="closed" and "values=on" in run("amixer","-c2","cget","numid=5"),"busy or disabled")
    must(aes()==[4,130,0,2] and default()=="alsa_output.pci-0000_00_03.0.hdmi-surround","original route")
def main():
    device()
    raw=zlib.decompress(base64.b64decode(DATA))
    must(hashlib.sha256(raw).hexdigest()==PIN,"data transfer")
    hd=CODEC=="DTS_HD"
    rate,ch=(192000,8) if hd else (48000,2)
    want=[4 if CODEC=="PCM" else 6,130,0,14 if hd else 2]
    dev="hdmi:CARD=HDMI_1,DEV=0,"+",".join("AES%d=0x%02x"%(i,x) for i,x in enumerate(want))
    cmd=["aplay","-q","-D",dev,"-t","raw","-f","S16_LE","-r",str(rate),"-c",str(ch),
        "--disable-resample","--disable-channels","--disable-format","--disable-softvol","--fatal-errors",
        "--buffer-time=200000","--period-time=25000"]
    p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    end=threading.Event()
    locked=threading.Event()
    stats=[0]
    def feed():
        zero=bytes(len(raw)//32)
        try:
            while not end.is_set():
                if locked.is_set():
                    for i in range(0,len(raw),len(zero)):
                        if end.is_set():break
                        p.stdin.write(raw[i:i+len(zero)])
                        stats[0]+=1
                else:p.stdin.write(zero)
        except BrokenPipeError:pass
        finally:
            try:p.stdin.close()
            except OSError:pass
    th=threading.Thread(target=feed,daemon=True)
    th.start()
    try:
        limit=time.monotonic()+2.5
        while time.monotonic()<limit and "RUNNING" not in read_pcm("status"):
            must(p.poll() is None,"ALSA rejected stream")
            time.sleep(.04)
        spec=read_pcm("hw_params")
        def live():
            return (re.search(r"owner_pid\s*:\s*"+str(p.pid)+r"\b",read_pcm("status")) and
                  "RUNNING" in read_pcm("status") and p.poll() is None and aes()==want)
        must(live() and "format: S16_LE" in spec and ("channels: "+str(ch)) in spec and
             ("rate: "+str(rate)+" ") in spec and link()==EDID,"playback readback")
        locked.set()
        start=time.monotonic()
        deadline=start+6
        msg("ready",[CODEC,p.pid,spec.splitlines(),aes(),link(),PIN])
        t=start
        while time.monotonic()<min(deadline,start+90):
            if select.select([0],[],[],.18)[0]:
                data=os.read(0,1)
                if data!=b"K":break
                deadline=time.monotonic()+5
            if time.monotonic()>=t:
                t=time.monotonic()+.47
                good=bool(live())
                dig=link()
                msg("sample",[round(time.monotonic()-start,3),good,dig,stats[0]])
                if not good or dig!=EDID:break
    finally:
        end.set()
        th.join(.6)
        if p.poll() is None:
            try:p.wait(timeout=1.3)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=2)
        msg("done",[p.returncode,stats[0],aes(),read_pcm("status").strip(),default(),p.stderr.read().decode("ascii","replace")[-184:]])
if __name__=="__main__":main()
