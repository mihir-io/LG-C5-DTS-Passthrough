"""Fixed Onn and C5. The host prepares one run and restores the foreground.
All format rollback, deadlines, source cutoff and TV recovery run on-device.
"""
import base64,json,re,secrets,subprocess,sys,time
from hashlib import sha256
from route_drop import stamp,ADB,shell,status,LINK,check,ROOT,source,ssh
OUT=ROOT/"build/core-peer"
DEX="1428cdc3b94d951d78318d50a6bce7347751ba80927d45a316b1d2a027bd97f6"
IEC="a6edcc449e3efc8e3221e7e8a33a0f2a1d45f33c9e6ea71c327da62e11a2b643"
MEDIA={"peer.dex":(OUT/"classes.dex",DEX),"silent.iec":(ROOT.parent/"Stage2-core/silent.iec",IEC)}
BASE=dict(app="NHK",started=1,mode="3",formats="5,6,14")
IDLE=dict(BASE,app="home",started=0)

def checked(x):
    return sha256(x).hexdigest()

def code():
    pins=json.loads((ROOT/"build/routedrop/live.json").read_text())["sha256_lf"]
    pins.update({"card_stock.py":"e2641d5eb393b071ae910dd4261d99691dab665b3cb402b1c2896b9bb505dc73",
                 "card_return.py":"0d40cd9c07d0ee9b475592aa63c7b004fc738f3774f8c112d693aa7ebaff845b"})
    names=("pcm_observe.py","pcm_window.py","format_observer.py","card_stock.py","card_return.py")
    for n in names+("pcm_trial.py","C5Transition.java","../Stage2-core/control/C5Control.java"):
        check(checked(source(n)[:-1].encode())==pins[n],"modified "+n)
    hand=source("pcm_trial.py")
    text="".join(source(n) for n in names)+hand[hand.index("def mixer_request"):hand.index("def fresh")]
    text+=source("core_tv.py")
    check(text.count("cset")==1 and text.count("numid=81")==1 and
          all(word not in text for word in ("insmod","rmmod","/bin/sh")),"control scope")
    compile(text,"<source>","exec")
    return text

def on_device(stage,mode):
    check(mode in ("source","core","long") and re.fullmatch(r"/data/local/tmp/core[.][a-zA-Z0-9]{8}",stage),"stage")
    return """set -e
key=encoded_surround_output_enabled_formats
[ "$(settings get global encoded_surround_output)" = 3 ]
[ "$(settings get global $key)" = 5,6,14 ]
restore() {
  if [ "$(settings get global $key)" = 5,6,7,14 ]; then
    settings put global "$key" 5,6,14
  fi
  echo RESTORED "$(settings get global $key)"
}
trap restore EXIT
trap 'exit 3' HUP INT TERM
settings put global "$key" 5,6,7,14
sleep 2
[ "$(settings get global $key)" = 5,6,7,14 ]
timeout %d env CLASSPATH=%s/peer.dex app_process / C5CorePeer %s %s/silent.iec
"""%(36 if mode=="long" else 25,stage,mode,stage)

def nhk():
    s=status()
    if s["app"]=="home":
        shell("am start -n jp.or.nhk.nhkworld.tv/.ui.MainActivity")
    for i in range(7):
        time.sleep(.8)
        s=status()
        if s["app"]=="NHK" and s["started"]:break
    return s

def summary(v):
    tv=v.get("tv",{})
    print({k:v[k] for k in ("when","mode","before","source","source_exit","player_error",
             "tv_exit","tv_error","error","removed","cleanup_error","after","clean") if k in v})
    if tv:
        print({k:tv[k] for k in ("active","attempted","errors","renewals","cut_us","trailer_ack",
                  "total_us","baseline_back","driver") if k in tv})
        x=tv["stream"]+tv["trailer"]
        print("Rows",len(x),"HDMI",sorted(set(t[1] for t in x if t)),"DTS",
              [t for t in x if t and t[1]=="DTS" and t[11]][-2:])
        print("Recovered",tv["after"][-1:])

def start(cmd):
    return subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)

def run(pipe,pin,mode,name):
    check(re.fullmatch("[a-z][a-z0-9-]{1,24}",name) and mode=="source","stock source only")
    path=OUT/(name+".json")
    check(not path.exists(),"run already exists")
    program=code()
    arg=""
    for file,digest in MEDIA.values():check(checked(file.read_bytes())==digest,"wrong media file")
    compile(program+"\nrun_peer(2048,b''"+arg+")","<C5>","exec")
    tv=player=stage=None
    home=False
    v=dict(when=stamp(),mode=mode,source=[],removed=False,clean=False,dex=DEX,sample=IEC,
           program=checked((program+arg).encode("ascii")))
    token=secrets.token_bytes(32)
    def redact(x):
        return str(x).replace(token.hex(),"[omitted]").replace(base64.b64encode(token).decode(),"[omitted]")[:500]
    try:
        tv=start(ssh(pipe,pin))
        v["before"]=status()
        check(v["before"]==BASE,"expected NHK")
        p=shell("mktemp -d /data/local/tmp/core.XXXXXXXX")
        check(re.fullmatch(r"/data/local/tmp/core\.[A-Za-z0-9]{8}",p),"directory")
        stage=p
        for item,(file,digest) in MEDIA.items():
            p=stage+"/"+item
            subprocess.run(ADB+["push",str(file),p],timeout=8,check=True,stdout=subprocess.PIPE)
            check(shell("chmod 400 "+p+" && sha256sum "+p).split()[0]==digest,"copy")
        check(status()==BASE and tv.poll() is None,"state changed")
        home=True
        shell("input keyevent KEYCODE_HOME")
        time.sleep(.85)
        check(status()==IDLE,"source busy")
        player=start(ADB+["shell","-T",on_device(stage,mode)])
        player.stdin.write(base64.b64encode(token))
        player.stdin.flush()
        while True:
            line=player.stdout.readline().decode("ascii","replace").strip()
            if not line:raise ValueError("peer did not arm")
            v["source"].append(redact(line))
            if line.startswith("READY "):break
            check(len(v["source"])<8,"no ready signal")
        check(re.fullmatch(r"READY [0-9]{4,5} "+LINK,line) and
              ("CAP true true "+LINK in v["source"] or
               (mode=="source" and "CAP true false "+LINK in v["source"])),"HDMI capability")
        entry="\nrun_peer(%d,bytes.fromhex('%s')%s)\n"%(int(line.split()[1]),token.hex(),arg)
        v["sent"]=True
        out,err=tv.communicate((program+entry).encode("ascii"),timeout=42)
        v["tv_exit"]=tv.returncode
        if err:v["tv_error"]=redact(err.decode("ascii","replace")[-500:])
        if out.strip():v["tv"]=json.loads(out)
    except Exception as exc:
        v["error"]=redact(exc)
    finally:
        if tv is not None and tv.poll() is None:
            try:tv.communicate(timeout=18)
            except subprocess.TimeoutExpired:v["tv_timeout"]=True
        if player is not None:
            try:
                out,err=player.communicate(timeout=30)
                v["source"].extend(redact(s) for s in out.decode("ascii","replace").splitlines())
                v["source_exit"]=player.returncode
                if err:v["player_error"]=redact(err.decode("ascii","replace")[-460:])
            except Exception as exc:v["player_error"]=redact(exc)
        try:
            if stage:
                for item,(_,digest) in MEDIA.items():
                    p=stage+"/"+item
                    if shell("test ! -e "+p+" || sha256sum "+p).split()[:1]==[digest]:
                        shell("rm "+p)
                shell("rmdir "+stage+" && test ! -e "+stage)
                v["removed"]=True
        except Exception as e:v["cleanup_error"]=redact(e)
        r=v.get("tv",{})
        try:
            if player is not None and player.poll() is not None and status()["formats"]=="5,6,7,14":
                shell("settings put global encoded_surround_output_enabled_formats 5,6,14")
                v["host_restore"]=True
            ok=not v.get("sent") or (mode=="source" or r.get("driver",{}).get("removed"))
            v["after"]=nhk() if home and ok else status()
        except Exception as exc:v["app_error"]=redact(exc)
        v["clean"]=bool(v["removed"] and v.get("after")==BASE and not v.get("host_restore") and
            v.get("tv_exit")==v.get("source_exit")==0 and "RESTORED 5,6,14" in v["source"]
            and r.get("baseline_back") and r.get("attempted")==[1,0] and r.get("trailer_ack") and
            r.get("source_released") and r.get("renewals",0)>1 and not r.get("errors") and
            not any(k in v for k in ("error","tv_error","cleanup_error","tv_timeout","app_error")))
        v["done"]=stamp()
        path.write_text(json.dumps(v,separators=(",",":"))+"\n",encoding="ascii")
        summary(v)
    if not v["clean"]:raise SystemExit(1)

if __name__=="__main__":
    if len(sys.argv)==1:
        print("C5 stock-source program",checked(code().encode()))
        for f,h in MEDIA.values():check(checked(f.read_bytes())==h,"artifact")
    else:run(*sys.argv[1:])
