"""PC-only bridge for the fixed SNA and C5. The TV uses stdin only.
The two local processes have independent, bounded audio windows. No SSH
credentials are embedded or logged. No file transfer to the TV.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
OUT = ROOT/"build"/"transition"
LINK = "29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a"


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def make_program(live):
    pins=json.loads((ROOT/"pcm-results.json").read_text())["offline_and_readback"]["sha256_lf"]
    def read(name):
        data = (ROOT/name).read_text(encoding="ascii")
        if name in pins:
            check(hashlib.sha256(data.encode()).hexdigest()==pins[name],"PCM helper changed")
        return data
    parts=[read("pcm_observe.py"), read("pcm_window.py"), read("format_observer.py")]
    if live:
        req=read("pcm_trial.py")
        parts.append(req[req.index("def mixer_request"):req.index("def fresh")])
        parts.append("trial_main(mixer_request)")
    else:
        parts.append("trial_main()")
    src="\n".join(parts)+"\n"
    check(("cset" in src)==live and src.count("cset")==int(live),"wrong build")
    compile(src,"<stream>","exec")
    return src.encode("ascii")


def summarize(r):
    rows=r["rows"]
    valid=[x for x in rows if isinstance(x,list)]
    changes=[]
    for a in valid:
        state=[a[1],a[3],a[7],a[8],a[9]]
        if not changes or state!=changes[-1][1]:
            changes.append([a[0],state])
    ac=[x for x in valid if x[1]=="AC3" and x[2]==48000 and x[3]=="AC3" and
        x[4:7]==[1,6,"On"] and x[7]==[2,2,0,0,0]]
    detailed=[x for x in ac if x[11]==1 and x[12] is not None and x[12]>=0 and x[13:15]==[1,1]]
    def pcm(x):
        return x[1]=="PCM" and x[3]=="PCM" and x[4:7]==[1,2,"On"] and x[7]==[2,1,2,0,0]
    brackets=bool(ac and any(pcm(x) and x[0]<ac[0][0] for x in valid) and
                  any(pcm(x) and x[0]>ac[-1][0] for x in valid))
    gaps=[b[0]-a[0] for a,b in zip(valid,valid[1:])]
    return dict(samples=len(rows),bad=len(rows)-len(valid), AC3=len(ac), detailed_AC3=len(detailed),
                es_counts=[x[12] for x in detailed], max_gap_us=max(gaps,default=0),
                PCM_brackets=brackets, sequence=changes[:24],
                software_held=bool(r["attempted"] and len(rows)==len(valid) and valid and
                all(x[8:10]==[1,1] and x[15] in (None,1) for x in valid) and
                not any(r.get(key) for key in ("watch_incomplete","loss","errors"))))


def bridge(mode, address, pipe, hostkey, digest):
    check(mode in ("preview","receiver-muted-live"),"mode")
    live=mode=="receiver-muted-live"
    check(re.fullmatch(r"/data/local/tmp/c5arc\.[A-Za-z0-9]{8}",address),"stage path")
    program=make_program(live)
    check(hashlib.sha256(program).hexdigest()==digest,"unverified source program")
    path=OUT/("live.json" if live else "preview.json")
    if live:
        check(not path.exists(),"single live trial already recorded")
        dry=json.loads((OUT/"preview.json").read_text())
        check(dry.get("preview_passed") and dry["digest"]==hashlib.sha256(make_program(False)).hexdigest(),
              "read-only rehearsal missing")
    log=dict(mode=mode,digest=digest,events=[],source=[],sent=False)
    player = tv = None
    adb=["adb.exe","-s","192.0.2.227:5555","shell","-T"]
    tv_cmd=["plink.exe","-batch","-ssh","-T","-noagent","-hostkey",hostkey,"-pwfile",pipe,
            "root@192.0.2.230","python3 -IBS -u -"]
    try:
        # Start the pinned SSH transport, keeping its input empty while
        # waiting for the Onn readiness message. No output request yet.
        tv=subprocess.Popen(tv_cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        player=subprocess.Popen(adb+["timeout 24 env CLASSPATH="+address+"/trial.dex app_process / "
                   "C5Transition armed "+address+"/ac3.iec"],stdin=subprocess.PIPE,
                   stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        line=player.stdout.readline().decode("ascii","replace").strip()
        log["source"].append(line)
        check(re.fullmatch(r"READY \d+ "+LINK,line),"Onn did not confirm stock EDID")
        ready=time.monotonic()
        tv.stdin.write(program)
        tv.stdin.close()
        began=None
        for data in tv.stdout:
            msg=data.decode("ascii","replace").strip()
            if msg.startswith("RESULT "):
                log["result"]=json.loads(msg[7:])
                break
            at=time.monotonic()
            log["events"].append([msg,round((at-ready)*1000,2)])
            if msg=="BEGIN":
                began=at
            if msg=="HELD" and live and began and at-began<1.6 and at-ready<10 and not log["sent"] and not log.get("stop"):
                check(player.poll() is None,"player exited")
                player.stdin.write(b"G\n")
                player.stdin.flush()
                log["sent"]=True
            elif msg in ("PREVIEW","HELD","STOP"):
                log["stop"]=True
                try:
                    player.stdin.write(b"X\n")
                    player.stdin.flush()
                except (BrokenPipeError,OSError):
                    pass
        log["tv_exit"]=tv.wait(timeout=4)
        log["tv_error"]=tv.stderr.read(1500).decode("ascii","replace")
    except Exception as exc:
        log["exception"]=str(exc)
    finally:
        if player:
            try:
                player.stdin.close()
            except OSError:
                pass
            try:
                log["source_exit"]=player.wait(timeout=12)
                log["source"]+=player.stdout.read(3500).decode("ascii","replace").splitlines()
            except subprocess.TimeoutExpired:
                log["source_exit"]="unknown"
        if tv and not tv.stdin.closed:
            tv.stdin.close()
        r=log.get("result")
        if r:
            log["analysis"]=a=summarize(r)
            if not live:
                log["preview_passed"]=bool(r["baseline_back"] and not r["attempted"] and
                      not any(r.get(k) for k in ("errors","loss","watch_incomplete")) and
                      a["samples"]>220 and a["max_gap_us"]<125000 and a["bad"]==0 and
                      all(x[1]=="PCM" and x[7]==[2,1,2,0,0] and x[10]==r["base"]["underflow"]
                          for x in r["rows"]) and "NO_AUDIO_SENT" in log["source"] and
                      log.get("source_exit")==log.get("tv_exit")==0 and not log.get("exception"))
        path.write_text(json.dumps(log,indent=None)+"\n",encoding="utf-8")
        small={k:v for k,v in log.items() if k!="result"}
        if r:
            small["state"]={k:v for k,v in r.items() if k not in ("columns","rows","base","after")}
        print(json.dumps(small))
        if not r or not r["baseline_back"] or not live and not log.get("preview_passed"):
            raise SystemExit(1)


if __name__=="__main__":
    bridge(*sys.argv[1:])
