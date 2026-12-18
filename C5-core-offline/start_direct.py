"""PC launcher and recorder only. No PC decisions after the counters start.
Expects a checked, temporary Onn DEX and a one-use local SSH input pipe.
"""
from hashlib import sha256
import base64
import json
from pathlib import Path
import re
import secrets
import struct
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
OUT=ROOT/"build"/"direct"
SOURCES=("pcm_observe.py","counter_pcm.py","direct_observer.py","counter_watch.py")
def body():
    return "\n".join((ROOT/path).read_text(encoding="ascii") for path in SOURCES)+"\n"

def check(value,msg):
    if not value: raise ValueError(msg)

def launch(stage,pipe,pin,expected,artifact,n,delay,label):
    n,delay=int(n),int(delay)
    check(1<=n<=750 and delay in (0,5) and n>=delay,"count")
    check(re.fullmatch(r"/data/local/tmp/c5pulse\.[a-zA-Z0-9]{8}",stage),"directory")
    check(re.fullmatch("[a-z0-9-]{1,32}",label),"label")
    file=OUT/(label+".json")
    check(not file.exists(),"record already exists")
    code=body()
    check(sha256(code.encode()).hexdigest()==expected and "cset" not in code and
          "open(path, \"rb\")" in code,"changed reader")
    check(sha256((OUT/"classes.dex").read_bytes()).hexdigest()==artifact,"changed counter")
    # The two processes get independent stdin. The random correlation key
    # lasts for this process only. No key appears in argv or the results.
    secret=secrets.token_bytes(32)
    epoch=secrets.randbelow(2**62)+1
    def start(args):
        return subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    tv=start(["plink.exe","-batch","-ssh","-T","-noagent","-hostkey",pin,"-pwfile",pipe,
              "root@192.0.2.230","python3 -IBS -u -"])
    onn=None
    try:
        onn=start(["adb.exe","-s","192.0.2.227:5555","shell","-T",
                   "timeout 22 env CLASSPATH="+stage+"/pulse.dex app_process / OnnCounter"])
        onn.stdin.write(base64.b64encode(struct.pack(">Qi",epoch,n)+secret))
        onn.stdin.flush()
        hello=onn.stdout.readline().decode("ascii","replace").strip()
        if not re.fullmatch(r"READY [0-9]{4,5}",hello):
            err=onn.stderr.read(480).decode("utf8","replace") if not hello else "unexpected greeting"
            raise RuntimeError("Onn counter did not start "+err.replace(secret.hex(),"<redacted>"))
        port=int(hello.split()[1])
        check(1024<=port<=65535,"unexpected local port")
        split=label.startswith("split-")
        entry="tv_counter(%d,bytes.fromhex('%s'),%d,%d,%d,%r)\n"%(port,secret.hex(),epoch,n,delay,split)
        tvdata,terr=tv.communicate((code+entry).encode("ascii"),timeout=21)
        if tv.returncode:
            err=terr.decode("utf8","replace").replace(secret.hex(),"<redacted>")
            raise RuntimeError("TV observer "+err[-480:])
        sourcedata,serr=onn.communicate(timeout=12)
        a=json.loads(tvdata)
        if onn.returncode:
            print("C5 terminal",a["state"],a["observations"],a["after"]["underflow"])
            raise RuntimeError("Onn observer exit %d, %d bytes, "%(onn.returncode,len(sourcedata))
                               +serr.decode("utf8","replace")[-400:])
        b=json.loads(sourcedata)
        check(a["worker_reaped"] and a["before"]["underflow"]==a["after"]["underflow"],"end state")
        record=dict(scope="PCM timing counters only",split=split,trial=label,count=n,delay_after_read=delay,
                    observer_sha256=expected,counter_sha256=artifact,tv=a,source=b)
        with file.open("x",encoding="ascii") as f: json.dump(record,f,separators=(",",":"))
        print(label,a["state"],b["state"],a["observations"],b["accepted"],n,
              "counter",a["after"]["underflow"],"worker reaped",a["worker_reaped"])
        for key,values in (("latency",[row[2]-row[0] for row in b["rows"] if row[2]>0]),
                           ("status",[row[1] for row in a.get("local",a["rows"]) if row[1]>0])):
            if values:
                print(key,len(values),min(values),sorted(values)[len(values)//2],max(values))
        print("last request",b["rows"][-1:] or None,"Onn cutoff and last deadline",
              b["cut_us"],b["due_us"])
    finally:
        for p in (tv,onn):
            if p is not None:
                if p.poll() is None: p.kill()
                p.wait()
                for f in (p.stdin,p.stdout,p.stderr): f.close()

if __name__=="__main__":
    launch(*sys.argv[1:])
