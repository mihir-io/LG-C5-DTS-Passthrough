"""One temporary C5 HDMI profile window. Stage 1D, short stock input
confirmation, one protected core playback, restoration and NHK return.
"""
import queue,threading
from core_peer import (base64,json,re,secrets,subprocess,sys,time,stamp,ADB,shell,status,check,ROOT,
                       ssh,OUT,checked,BASE,IDLE,on_device,nhk,start,source)
from core_package import build,TRIAL_LINK,PIN,FILES,LONG_FILES,LONG_PIN

def safe_input():
    x=shell("cat /sys/class/amhdmitx/amhdmitx0/rawedid")
    return checked(bytes.fromhex(x))

def prepare():
    d=shell("mktemp -d /data/local/tmp/core.XXXXXXXX")
    check(re.fullmatch(r"/data/local/tmp/core\.[a-zA-Z0-9]{8}",d),"path")
    return d
def copy(stage,files):
    for n,(file,h) in files.items():
        q=stage+"/"+n
        subprocess.run(ADB+["push",str(file),q],timeout=9,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        check(shell("chmod 400 "+q+" && sha256sum "+q).split()[0]==h,"copy")
def clean(stage,files):
    for n,(_,h) in files.items():
        q=stage+"/"+n
        if shell("test ! -e "+q+" || sha256sum "+q).split()[:1]==[h]:shell("rm "+q)
    shell("rmdir "+stage+" && test ! -e "+stage)

def summarize(r):
    rows=r.get("stream",[])+r.get("trailer",[])
    print("TV", {k:r.get(k) for k in ("errors","attempted","renewals","cut_us","source_released",
            "trailer_ack","baseline_back","total_us")},flush=True)
    print("formats",sorted({a[1] for a in rows if a}),"DTS", [a for a in rows if a and
        a[1]=="DTS" and a[11]][-2:],flush=True)
    if "driver" in r:print("session",{k:v for k,v in r["driver"].items() if k not in
        ("initial","held_pcm","window","stopped_us")},flush=True)
def on_player(stage,tag,token,trial):
    check(status()==IDLE,"source not idle")
    check(safe_input()==TRIAL_LINK,"Onn profile")
    p=start(ADB+["shell","-T",on_device(stage,tag)])
    trial["proc"]=p
    p.stdin.write(base64.b64encode(token))
    p.stdin.flush()
    lines=trial["out"]=[]
    for i in range(7):
        s=p.stdout.readline().decode("ascii","replace").strip()
        if not s:break
        lines.append(s[:180])
        if re.fullmatch(r"READY [0-9]{4,5} "+TRIAL_LINK,s):
            check(lines[0]=="CAP true true "+TRIAL_LINK,"Android did not accept DTS")
            return int(s.split()[1])
    raise ValueError(tag+" not ready")
def end_player(trial):
    p=trial.pop("proc",None)
    if not p:return
    out,err=p.communicate(timeout=28)
    trial["out"].extend(out.decode("ascii","replace").splitlines())
    trial["exit"]=p.returncode
    if err:trial["error"]=err.decode("ascii","replace")[-400:]
    trial["idle"]=status()
    print("Onn",trial,flush=True)
def good(trial,r,n):
    return bool(trial.get("exit")==0 and trial.get("idle")==IDLE and
         "RESTORED 5,6,14" in trial["out"] and
         any(s.startswith("END %d %d 0 "%(n,n*512)) for s in trial["out"]) and
         any(s.startswith("TRAILER ") and s.endswith(" eof "+TRIAL_LINK) for s in trial["out"])
         and r.get("baseline_back") and r.get("attempted")==[1,0] and r.get("trailer_ack")
         and not r.get("errors") and r.get("source_released") and r["renewals"]>2)

def run(pipe,pin,mode,name):
    check(mode in ("check","live","long-check","long-live") and re.fullmatch("[a-z0-9-]{2,20}",name),"args")
    live=mode in ("live","long-live")
    extended=mode.startswith("long-")
    files=LONG_FILES if extended else FILES
    path=OUT/(name+".json")
    check(not path.exists(),"file exists")
    text,args=build(live,extended)
    fingerprint=checked((text+args).encode())
    if live:
        previous=json.loads((OUT/("verify-"+fingerprint[:12]+".json")).read_text())
        check(previous["pass"] and previous["live"] is False and previous["target"]==fingerprint,
              "preflight")
    v=dict(live=live,utc=stamp(),package=fingerprint,players={},dex=LONG_PIN if extended else PIN,
           bursts=1500 if extended else 240)
    if not live:
        v["target"]=checked(("".join(build(True,extended))).encode())
        path=OUT/("verify-"+v["target"][:12]+".json")
    key=[secrets.token_bytes(32),secrets.token_bytes(32)]
    def suppress(err):
        x=str(err)
        for t in key:x=x.replace(t.hex(),"[omitted]").replace(base64.b64encode(t).decode(),"[omitted]")
        return x[:320]
    prog=(text+"\ncombined("+args+",[bytes.fromhex('"+key[0].hex()+"'),bytes.fromhex('"+
          key[1].hex()+"')],"+str(live)+")\n").encode("ascii")
    # Length framing separates program data from the two source port numbers.
    call=ssh(pipe,pin)
    call[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(prog))+"))'"
    tv=start(call)
    events=queue.Queue()
    def reader():
        try:
            for line in tv.stdout:events.put(json.loads(line))
        finally:events.put(["eof",{}])
    threading.Thread(target=reader,daemon=True).start()
    stage=None
    home=False
    sent=False
    eof=False
    trial={}
    try:
        v["onn_start"]=status()
        check(v["onn_start"]==BASE,"NHK not in foreground")
        if live:
            stage=prepare()
            copy(stage,files)
            check(tv.poll() is None and status()==BASE,"device changed")
            home=True
            shell("input keyevent KEYCODE_HOME")
            time.sleep(.85)
            check(status()==IDLE,"source busy")
        tv.stdin.write(prog)
        tv.stdin.flush()
        sent=True
        while True:
            tag,res=events.get(timeout=132)
            if tag=="eof":
                eof=True
                break
            check(tag in ("diagnostic_present","before","profile","source","core","reason","end") and tag not in v,"event")
            v[tag]=res
            print(stamp(),tag,flush=True)
            if tag=="reason":print(res,flush=True)
            if tag=="end":
                print({k:z for k,z in res.items() if k!="final"},flush=True)
                break
            if tag in ("source","core"):
                summarize(res)
                end_player(trial)
                check(good(trial,res,80 if tag=="source" else v["bursts"]),tag+" incomplete")
            if live and tag in ("profile","source"):
                nxt="source" if tag=="profile" else "core"
                if tag=="source":
                    check(sum(1 for a in res["stream"] if a and a[1:3]==["DTS",48000] and
                        a[4]==0 and a[8]==a[9]==a[11]==a[15]==1)>=2,"no DTS at C5")
                trial=v["players"][nxt]={}
                long_play=extended and nxt=="core"
                if long_play:
                    v["watch_utc"]=stamp()
                    print("WATCH",v["watch_utc"],flush=True)
                    time.sleep(1.6)
                port=on_player(stage,"long" if long_play else nxt,key[0 if nxt=="source" else 1],trial)
                tv.stdin.write(("%d\n"%port).encode())
                tv.stdin.flush()
    except Exception as exc:
        v["error"]=suppress(exc)
        print("host",v["error"],flush=True)
    finally:
        try:tv.stdin.close()
        except OSError:pass
        if sent and not eof and "end" not in v:
            try:
                while True:
                    tag,res=events.get(timeout=137)
                    if tag=="eof":break
                    v[tag]=res
                    if tag=="end":break
            except queue.Empty:v["lost"]=True
        try:
            v["exit"]=tv.wait(timeout=5)
            err=tv.stderr.read().decode("ascii","replace")
            if err:v["stderr"]=suppress(err[-320:])
        except Exception as e:v["exit_error"]=suppress(e)
        try:
            end_player(trial)
            if stage:
                if status()["formats"]=="5,6,7,14":
                    shell("settings put global encoded_surround_output_enabled_formats 5,6,14")
                    v["host_restore"]=True
                clean(stage,files)
                v["cleanup"]=True
        except Exception as e:v["cleanup_error"]=suppress(e)
        try:
            if home and (not sent or v.get("end",{}).get("restored") or
                         ("core" not in v["players"] and not v.get("lost"))):
                v["onn_end"]=nhk()
            else:v["onn_end"]=status()
            v["hdmi_end"]=safe_input()
        except Exception as e:v["app_error"]=suppress(e)
        end=v.get("end",{})
        v["pass"]=bool(end.get("restored") and end.get("returned") and
            v.get("onn_end")==BASE and v.get("hdmi_end")==v["before"]["ports"][0] and
            v.get("exit")==0 and not any(k in v for k in ("error","stderr","reason","lost",
                      "cleanup_error","app_error","host_restore")) and
            (not live or v.get("cleanup") and v.get("core",{}).get("baseline_back") and
             v["core"].get("driver",{}).get("restored") and v["core"]["driver"].get("ram_clear")))
        v["finished"]=stamp()
        path.write_text(json.dumps(v,separators=(",",":"))+"\n",encoding="ascii")
        print({k:x for k,x in v.items() if k not in ("players","before","core","source","profile",
               "package","target","dex","end")}, {k:y for k,y in end.items() if k!="final"})
    if not v["pass"]:raise SystemExit(1)

if __name__=="__main__":run(*sys.argv[1:])
