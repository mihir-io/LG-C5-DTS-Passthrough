"""PC timing test of the read-only TV status path. No playback commands."""
import hashlib,json,re,shlex,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
OUT=ROOT/"build"/"source-gate"
def check(v,msg):
    if not v:raise ValueError(msg)
def take(p):
    s=p.stdout.readline().decode("ascii","replace").strip()
    if not s:raise RuntimeError("diagnostic process closed")
    return s
def give(p,s):
    p.stdin.write((s+"\n").encode("ascii"))
    p.stdin.flush()
def execute(path,pipe,hostkey,sha):
    check(re.fullmatch(r"/data/local/tmp/c5time\.[A-Za-z0-9]{8}",path),"stage path")
    src=(ROOT/"clock_reader.py").read_text(encoding="ascii")
    check(hashlib.sha256(src.encode()).hexdigest()==sha and "cset" not in src,"wrong build")
    cmd=["plink.exe","-batch","-ssh","-T","-noagent","-hostkey",hostkey,"-pwfile",pipe,
         "root@192.0.2.230","python3 -IBS -u -c "+shlex.quote(src)]
    a=["adb.exe","-s","192.0.2.227:5555","shell","-T",
       "timeout 15 env CLASSPATH="+path+"/clock.dex app_process / C5ClockProbe"]
    def start(c):
        return subprocess.Popen(c,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    tv=start(cmd)
    player=None
    rows=[]
    try:
        baseline=take(tv)
        check(baseline.startswith("READY "),"TV baseline")
        player=start(a)
        check(take(player)=="READY","Onn baseline")
        give(player,"TIME_ONLY")
        for i in range(80):
            request=take(player)
            check(request=="Q "+str(i),"sequence")
            give(tv,request)
            tag,n,cost=take(tv).split()
            check(tag=="R" and int(n)==i,"response")
            give(player,"R "+n)
            stamp,x,dt,ok=take(player).split()
            check(stamp=="T" and int(x)==i and ok in ("0","1"),"measurement")
            rows.append([i,int(dt),int(cost),int(ok)])
        check(take(player)=="GAP","missing gap")
        # Only the PC relay delays a reply. No resource is held on the C5.
        time.sleep(.1)
        give(player,"LATE")
        close=take(player)
        check(close.startswith("CLOSED "),"no cutoff")
        receipt=take(player)
        finish=take(tv)
        check(receipt=="DONE "+str(sum(r[3] for r in rows)) and
              finish=="DONE "+baseline.split()[1],"incomplete check")
        check(player.wait(timeout=3)==tv.wait(timeout=3)==0,"diagnostic exit")
        result=dict(artifact="Clock and status only, no track or playback",
                    columns=["i","round_trip_us","tv_read_us","dry_counter_accepted"],
                    underflow=int(finish.split()[1]),late_gap_us=100000,cutoff_us=int(close.split()[1]),
                    first_status=16,series_accepted=sum(r[3] for r in rows),rows=rows,reader_sha256=sha,
                    diagnostic_sha256=hashlib.sha256((OUT/"classes.dex").read_bytes()).hexdigest())
        (OUT/"timing.json").write_text(json.dumps(result)+"\n")
        print(baseline,close,receipt,finish)
        for kind,part in [("transport",rows[:16]),("status",rows[16:])]:
            delays=sorted(r[1] for r in part)
            print(kind,len(part),"round trip us min median max",delays[0],delays[len(part)//2],delays[-1],
                  "max TV read",max(r[2] for r in part),"20ms or later",sum(v>=20000 for v in delays))
    except Exception:
        for p in (player,tv):
            if p and p.poll() is not None:
                print(p.stderr.read(800).decode("ascii","replace"))
        raise
    finally:
        for p in (player,tv):
            if p and not p.stdin.closed:
                try:p.stdin.close()
                except OSError:pass

if __name__=="__main__":
    execute(*sys.argv[1:])
