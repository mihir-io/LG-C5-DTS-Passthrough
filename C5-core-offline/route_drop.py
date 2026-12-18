"""Local host. Stage two temporary Onn files. Stream only code to the TV.
After the handshake the test, loss detection and recovery run on the devices.
"""
import base64
from datetime import datetime,timezone
from hashlib import sha256
import json
import re
import secrets
import subprocess
import sys
from pcm_interrupt import ROOT,source,ssh
from format_host import LINK,check

OUT=ROOT/"build"/"routedrop"
DEX="e275966b73f90610465975000fea23d995642d862322984233a6408a4351dea7"
FIX="8ee602d3a948e253e093f582c5f59ac35faf1adacc8da4bdd2ee3e71eb491427"
ADB=["adb.exe","-s","192.0.2.227:5555"]
BASE=("pcm_observe.py","pcm_window.py","format_observer.py")
def stamp():
    return datetime.now(timezone.utc).isoformat()

def program(active):
    pins=json.loads((ROOT/"format-live.json").read_text())["sha256_lf"]
    for name in (*BASE,"pcm_trial.py","C5Transition.java","../Stage2-core/control/C5Control.java"):
        check(sha256(source(name)[:-1].encode()).hexdigest()==pins[name],name)
    text="".join(source(k) for k in BASE)+source("route_drop_tv.py")
    if active:
        s=source("pcm_trial.py")
        text+=s[s.index("def mixer_request"):s.index("def fresh")]
    check(text.count("cset")==int(active) and text.count("numid=81")==int(active),"control")
    compile(text,"<c5>","exec")
    return text

def shell(command):
    return subprocess.check_output(ADB+["shell",command],timeout=6).decode().strip()

def status():
    focus=shell("dumpsys window | grep mCurrentFocus=")
    app=("home" if "com.spocky.projengmenu" in focus else
         "NHK" if "jp.or.nhk.nhkworld.tv" in focus else "other")
    return dict(app=app,started=int(shell("dumpsys audio | grep -cE 'AudioPlaybackConfiguration .*state:started' || true")),
                mode=shell("settings get global encoded_surround_output"),
                formats=shell("settings get global encoded_surround_output_enabled_formats"))

def independent(pipe,pin):
    code=source("pcm_observe.py")+"print(json.dumps(preview()))\n"
    out=subprocess.check_output(ssh(pipe,pin),input=code.encode("ascii"),timeout=12)
    record=json.loads(out)
    record["utc"]=stamp()
    (OUT/"post.json").write_text(json.dumps(record,indent=2)+"\n")
    print("Independent PCM reads",len(record["samples"]),record["samples"][-1])

def trial(pipe,pin,mode,name):
    check(mode in ("rehearse","once") and re.fullmatch(r"[a-z0-9-]+",name),"use a named trial")
    active=mode=="once"
    data=program(active)
    record=OUT/(name+".json")
    check(not record.exists(),"already recorded")
    files={"drop.dex":(OUT/"classes.dex",DEX),
           "silent.iec":(ROOT.parent/"Stage2-core"/"control"/"ac3.iec",FIX)}
    for file,digest in files.values():
        check(sha256(file.read_bytes()).hexdigest()==digest,"changed file")
    sums={k:sha256(source(k)[:-1].encode()).hexdigest() for k in
          (*BASE,"pcm_trial.py","route_drop_tv.py","RouteDrop.java","C5Transition.java",
           "../Stage2-core/control/C5Control.java","route_drop.py")}
    if active:
        dry=json.loads((OUT/"rehearsal.json").read_text())
        check(dry["sha256_lf"]==sums and dry["success"] and dry["mode"]=="rehearse" and
              dry["removed"] and dry["program"]==sha256(program(False).encode()).hexdigest(),
              "rehearsal required")
    log=dict(mode=mode,utc=stamp(),sha256_lf=sums,dex=DEX,fixture=FIX,
             program=sha256(data.encode()).hexdigest(),success=False,removed=False)
    def start(cmd):
        return subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    key=secrets.token_bytes(32)
    tv=start(ssh(pipe,pin))
    player=stage=None
    try:
        before=log["before"]=status()
        check(before["mode"]=="3" and before["formats"]=="5,6,14","Onn format settings")
        if active:check(before["app"]=="home" and not before["started"],"source busy")
        folder=shell("mktemp -d /data/local/tmp/c5route.XXXXXXXX")
        check(re.fullmatch(r"/data/local/tmp/c5route\.[A-Za-z0-9]{8}",folder),"folder")
        stage=folder
        for item,(file,digest) in files.items():
            p=stage+"/"+item
            subprocess.run(ADB+["push",str(file),p],timeout=9,check=True,stdout=subprocess.PIPE)
            check(shell("chmod 400 "+p+" && sha256sum "+p).split()[0]==digest,"copy")
        if active:check(status()==before,"Onn app changed")
        player=start(ADB+["shell","-T","timeout 19 env CLASSPATH="+stage+
                   "/drop.dex app_process / RouteDrop "+mode+" "+stage+"/silent.iec"])
        player.stdin.write(base64.b64encode(key))
        player.stdin.flush()
        line=player.stdout.readline().decode("ascii","replace").strip()
        if not re.fullmatch(r"READY [0-9]{4,5} "+LINK,line):
            raise ValueError("player failed "+line+" "+player.stderr.read(480).decode("ascii","replace"))
        port=int(line.split()[1])
        log["edid"]=line.split()[2]
        entry="drop_trial(%d,bytes.fromhex('%s')%s)\n"%(port,key.hex(),",mixer_request" if active else "")
        out,err=tv.communicate((data+entry).encode("ascii"),timeout=19)
        log["tv_exit"]=tv.returncode
        if err: log["tv_error"]=err.decode("ascii","replace")[-510:].replace(key.hex(),"[omitted]")
        if out.strip():log["tv"]=json.loads(out)
        stdout,stderr=player.communicate(timeout=8)
        log["source"]=stdout.decode("ascii","replace").splitlines()
        log["source_exit"]=player.returncode
        if stderr:log["player_error"]=stderr.decode("ascii","replace")[-550:]
    except Exception as e:
        log["error"]=str(e).replace(key.hex(),"[omitted]")
    finally:
        for p in (tv,player):
            if p is not None and p.poll() is None:
                try:p.communicate(timeout=20)
                except subprocess.TimeoutExpired:log["timeout"]=True
        try:
            if stage:
                for item,(_,digest) in files.items():
                    p=stage+"/"+item
                    if shell("test ! -e "+p+" || sha256sum "+p).split()[:1]==[digest]:
                        shell("rm "+p)
                shell("rmdir "+stage+" && test ! -e "+stage)
                log["removed"]=True
            log["after"]=status()
        except Exception as e:
            log["cleanup_error"]=str(e)
        r=log.get("tv",{})
        trace=log.get("source",[])
        log["success"]=bool(r.get("baseline_back") and not r["errors"] and r["switch_exit"]==73
              and log.get("removed") and log.get("source_exit")==log.get("tv_exit")==0
              and not any(log.get(k) for k in ("error","cleanup_error","timeout","tv_error"))
              and r["attempted"]==([1,0] if active else [])
              and log["before"]==log["after"] and
              (any(s.startswith("RELEASE eof ") for s in trace) and
               any(s.startswith("PCM_END frames=96000 ") for s in trace) if active else
               len(trace)==1 and trace[0].startswith("REHEARSED_EOF ")))
        log["finished"]=stamp()
        record.write_text(json.dumps(log,separators=(",",":"))+"\n",encoding="ascii")
        print({k:v for k,v in log.items() if k not in ("tv","sha256_lf","program","dex","fixture")})
        if r:
            print({k:r[k] for k in ("switch_exit","cue_us","confirmed_us","loss_us","switch_error",
                  "errors","attempted","restore_us","baseline_back") if k in r})
            print("Readings",len(r["rows"]),"at loss",r["rows"][r["switch_rows"]-1:r["switch_rows"]+1]
                  if r.get("switch_rows") else [],"returned",r["after"][-1:])
    if not log["success"]:raise SystemExit(1)

if __name__=="__main__":
    if sys.argv[3:]==["post"]:independent(*sys.argv[1:3])
    elif len(sys.argv)==5:trial(*sys.argv[1:])
    else:raise SystemExit("post or trial mode plus record name")
