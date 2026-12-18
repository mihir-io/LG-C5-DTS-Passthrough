"""PC launcher for the read-only PCM check and bounded track-loss trial."""
from pathlib import Path
from hashlib import sha256
import subprocess
import sys
import json

ROOT=Path(__file__).resolve().parent

def ssh(pipe,pin):
    return ["plink.exe","-batch","-noagent","-ssh","-T","-hostkey",pin,"-pwfile",pipe,
            "root@192.0.2.230","python3 -IBS -u -"]

def source(name):
    return (ROOT/name).read_text(encoding="ascii")+"\n"

def check_only(pipe,pin):
    code=source("pcm_observe.py")+"""
system_check()
h=fields(lines(AUDIO+"hdmi"),["HDMIConnected","Codec","AudioData","SamplingRate"])
print(h,flush=True)
if h["Codec"]=="PCM":
    print(json.dumps(preview()["samples"][-1]))
"""
    result=subprocess.run(ssh(pipe,pin),input=code.encode("ascii"),timeout=12)
    result.check_returncode()

def active(pipe,pin,artifact,name):
    import base64
    import re
    import secrets
    import struct
    out=ROOT/"build"/"interruption"
    dex=out/"classes.dex"
    if not re.fullmatch("pcm-interrupt-[a-z0-9]+",name):raise ValueError("name")
    record=out/(name+".json")
    if record.exists() or sha256(dex.read_bytes()).hexdigest()!=artifact:
        raise ValueError("output or artifact")
    code=(source("pcm_observe.py")+source("counter_pcm.py")+
          source("direct_observer.py").split("def observe_worker(")[0]+source("pcm_loss_observer.py"))
    if "cset" in code: raise ValueError("reader")
    adb=["adb.exe","-s","192.0.2.227:5555"]
    def android(s):
        return subprocess.check_output(adb+["shell",s],timeout=6).decode().strip()
    def idle():
        return ("com.spocky.projengmenu" in android("dumpsys window | grep mCurrentFocus=")
                and not android("dumpsys audio | grep -E 'AudioPlaybackConfiguration .*state:started' || true"))
    def start(cmd):
        return subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    key=secrets.token_bytes(32)
    epoch=secrets.randbelow(2**62)+1
    tv=start(ssh(pipe,pin))
    onn=stage=None
    result=dict(scope="One PCM-only test, terminal lost reply, read-only C5",
                dex=artifact,reader=sha256(code.encode()).hexdigest())
    try:
        if not idle():raise ValueError("Onn is not idle")
        folder=android("mktemp -d /data/local/tmp/c5pcm.XXXXXXXX")
        if not re.fullmatch(r"/data/local/tmp/c5pcm\.[A-Za-z0-9]{8}",folder):raise ValueError("folder")
        stage=folder
        path=stage+"/silent.dex"
        subprocess.run(adb+["push",str(dex),path],timeout=10,check=True,stdout=subprocess.PIPE)
        if android("chmod 400 "+path+" && sha256sum "+path).split()[0]!=artifact:
            raise ValueError("copy")
        if not idle():raise ValueError("Onn app changed")
        onn=start(adb+["shell","-T","timeout 16 env CLASSPATH="+path+" app_process / PcmInterrupt"])
        onn.stdin.write(base64.b64encode(struct.pack(">Qi",epoch,8)+key))
        onn.stdin.flush()
        hello=onn.stdout.readline().decode().strip()
        if not re.fullmatch("READY [0-9]{4,5}",hello):
            raise ValueError("Onn ready check "+onn.stderr.read(425).decode("ascii","replace"))
        entry="observe_pcm_loss(%d,bytes.fromhex('%s'),%d)\n"%(int(hello.split()[1]),key.hex(),epoch)
        td,te=tv.communicate((code+entry).encode("ascii"),timeout=12)
        sd,se=onn.communicate(timeout=12)
        if sd.strip():result["source"]=json.loads(sd)
        if td.strip():result["tv"]=json.loads(td)
        if "source" in result:print("source",result["source"])
        if "tv" in result:
            a=result["tv"]
            print("TV",a["questions_us"],len(a["read_us"]),a["errors"],a["after"]["underflow"])
        if onn.returncode or tv.returncode:
            raise RuntimeError(("TV "+te.decode("ascii","replace")[-420:]+" Onn "+
                                se.decode("ascii","replace")[-500:]).replace(key.hex(),"<redacted>"))
    finally:
        for p in (tv,onn):
            if p is not None:
                if p.poll() is None:p.kill()
                p.wait()
                for f in (p.stdin,p.stdout,p.stderr):f.close()
        if stage:
            if android("test ! -e "+path+" || sha256sum "+path).split()[:1]==[artifact]:
                android("rm "+path)
            android("rmdir "+stage+" && test ! -e "+stage)
            result["removed"]=True
            print("Temporary counter removed")
        if "source" in result or "tv" in result:
            record.write_text(json.dumps(result,indent=2)+"\n",encoding="ascii")
    if result["source"]["state"]!="RELEASED":raise ValueError("release not confirmed")

if __name__=="__main__":
    if sys.argv[3:]==["preview"]:check_only(sys.argv[1],sys.argv[2])
    elif len(sys.argv)==6 and sys.argv[3]=="pcm-loss":active(sys.argv[1],sys.argv[2],*sys.argv[4:])
    else: raise SystemExit("expected preview or authorized PCM-only interruption test")
