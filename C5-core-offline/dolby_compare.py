"""Single stock AC-3 control. Fixed 16 s local track, identical sampled
output mute, no EDID change, no module CLI and no Android settings writes."""
import base64,json,re,secrets,subprocess,sys,time
from core_peer import ROOT,stamp,ADB,shell,status,checked,check,BASE,IDLE,LINK,source,code,nhk,start,ssh
from live_core import safe_input,prepare,copy,clean,end_player

FOLDER=ROOT/"build/dolby-peer"
DEX="1ad4d7f33dce61d65b3478ecf35575cc1096f11d8c6c4b31c7b2981f22b72415"
IEC="8ee602d3a948e253e093f582c5f59ac35faf1adacc8da4bdd2ee3e71eb491427"
FILES={"peer.dex":(FOLDER/"classes.dex",DEX),
       "ac3.iec":(ROOT.parent/"Stage2-core/control/ac3.iec",IEC)}

CONTROL=r'''
DOLBY_CONTROL=True
def dolby_run(port,key,baseline):
    system_check()
    require(audio_absent() and profile_snapshot(ORIGINAL)==baseline,"changed profile")
    # Separate short log read so the input transition survives ring wrap.
    # The reader has no source socket, control handles or deadline duties.
    rd,wr=os.pipe()
    now=CLOCK()
    pid=os.fork()
    if not pid:
        try:
            os.close(rd)
            time.sleep(3.6)
            data=json.dumps(audio_events()[-10:]).encode("ascii")
            if len(data)<3500:os.write(wr,data)
        finally:os._exit(0)
    os.close(wr)
    report=run_peer(port,key,None,True)
    report["began"]=now
    report["finished"]=CLOCK()
    try:
        report["early"]=json.loads(os.read(rd,4096)) if select.select([rd],[],[],.4)[0] else []
        report["late"]=audio_events()
    except Exception as exc:report["log_error"]=type(exc).__name__
    finally:
        os.close(rd)
        os.waitpid(pid,os.WNOHANG)
    report["absent"]=audio_absent()
    report["unchanged"]=profile_snapshot(ORIGINAL)==baseline
    print(json.dumps(report,separators=(",",":")),flush=True)
'''

def program(readonly=False):
    for f,digest in FILES.values():check(checked(f.read_bytes())==digest,"changed artifact")
    text=code()
    if readonly:
        # Assemble a status-only program. Exclude the mixer operation, the
        # active driver session and any write-capable recovery procedure.
        text=text[:text.index("def mixer_request(")]
        text=text[:text.index("def recover(")]+source("card_stock.py")+source("card_return.py")
        tv=source("core_tv.py")
        text+=tv[:tv.index("def run_peer(")]+source("dolby_readonly.py")
        check(all(w not in text for w in ("mixer_request","setter(","driver.enter","driver.finish")),
              "getter-only TV")
    text+=source("profile_read.py")+CONTROL
    check(all(s not in text for s in ("setConfigs","insmod","rmmod","/bin/sh","systemctl restart"))
            and text.count("cset")==int(not readonly) and text.count("numid=81")==int(not readonly),
            "stock-only bundle")
    compile(text,"<control>","exec")
    return text

def reference():
    a=json.loads((ROOT/"long-core-live.json").read_text())["trial"]
    return a["before"]

def read(pipe,pin,name):
    data=source("pcm_observe.py")+source("card_stock.py")+source("profile_read.py")
    data+="\nprint(json.dumps(fresh_status()))\n"
    check("cset" not in data and "setConfigs" not in data,"read-only")
    cmd=ssh(pipe,pin)
    env=json.loads(subprocess.check_output(cmd,input=data.encode("ascii"),timeout=14))
    check(all(env[k]==v for k,v in reference().items()) and env["audio_absent"] and
          env["ram_clear"] and len(env["pcm"])==3,"TV changed")
    view=status()
    check((view==BASE or (name=="open-pre" and view==IDLE)) and safe_input()==LINK,"Onn changed")
    rec=dict(utc=stamp(),tv=env,onn=view,link=LINK,digest=checked(program(name.startswith("open-")).encode()))
    (FOLDER/(name+".json")).write_text(json.dumps(rec,indent=2)+"\n")
    print("Stable",name,view,"PCM",len(env["pcm"]),env["pcm"][-1]["pcm"],
        "mute",env["pcm"][-1]["controller_mute"],"underflow",env["pcm"][-1]["underflow"])

def play(pipe,pin,name):
    readonly=name.startswith("open-")
    text=program(readonly)
    ref=json.loads((FOLDER/("open-pre.json" if readonly else "pre.json")).read_text())
    check(checked(text.encode())==ref["digest"] and
          (ref["onn"]==BASE or (readonly and ref["onn"]==IDLE)),"preflight")
    path=FOLDER/(name+".json")
    check(not path.exists(),"already recorded")
    key=secrets.token_bytes(32)
    v=dict(utc=stamp(),digest=ref["digest"],dex=DEX,iec=IEC,player={},removed=False)
    tv=start(ssh(pipe,pin))
    stage=None
    home=False
    try:
        v["before"]=status()
        check(v["before"]==ref["onn"] and safe_input()==LINK,"source state")
        stage=prepare()
        copy(stage,FILES)
        check(tv.poll() is None and status()==v["before"],"source changed")
        v["watch"]=stamp()
        print("WATCH",v["watch"],flush=True)
        time.sleep(5)
        check(status()==v["before"] and safe_input()==LINK,"unexpected source")
        home=True
        if v["before"]==BASE:shell("input keyevent KEYCODE_HOME")
        time.sleep(.9)
        check(status()==IDLE,"source busy")
        command="timeout 36 env CLASSPATH="+stage+"/peer.dex app_process / C5CorePeer ac3 "+stage+"/ac3.iec"
        p=start(ADB+["shell","-T",command])
        trial=v["player"]
        trial.update(proc=p,out=[])
        p.stdin.write(base64.b64encode(key))
        p.stdin.flush()
        for i in range(7):
            line=p.stdout.readline().decode("ascii","replace").strip()
            check(line,"no direct playback")
            if re.fullmatch("READY [0-9]{4,5} "+LINK,line):break
            trial["out"].append(line[:190])
        else:raise ValueError("no ready")
        check(trial["out"][0]=="AC3 true true "+LINK,"AC3 unavailable")
        port=int(line.split()[1])
        v["sent"]=stamp()
        tail="\ndolby_run(%d,bytes.fromhex('%s'),%r)\n"%(port,key.hex(),reference())
        out,err=tv.communicate((text+tail).encode("ascii"),timeout=42)
        v["tv_exit"]=tv.returncode
        if err:v["tv_error"]=err.decode("ascii","replace")[-450:].replace(key.hex(),"[omitted]")
        if out.strip():v["tv"]=json.loads(out)
    except Exception as exc:v["error"]=str(exc)[:180].replace(key.hex(),"[omitted]")
    finally:
        if tv.poll() is None:
            try:tv.communicate(timeout=22)
            except subprocess.TimeoutExpired:v["timeout"]=True
        try:end_player(v["player"])
        except Exception as exc:v["player_error"]=str(exc)[:160]
        try:
            if stage:clean(stage,FILES);v["removed"]=True
        except Exception as exc:v["cleanup_error"]=str(exc)[:140]
        try:
            v["after"]=nhk() if home else status()
            v["link_after"]=safe_input()
        except Exception as exc:v["nhk_error"]=str(exc)[:140]
        r=v.get("tv",{})
        t=v["player"]
        end=[s.split() for s in t.get("out",[]) if s.startswith("END ")]
        v["head_delta"]=int(end[0][2])-768000 if len(end)==1 else None
        v["success"]=bool(v.get("tv_exit")==t.get("exit")==0 and t.get("idle")==IDLE and
            v["removed"] and v.get("after")==BASE and v.get("link_after")==LINK and
            len(end)==1 and end[0][1]=="500" and end[0][3]=="0" and v["head_delta"]==0 and
            any(s.startswith("CARRIER bytes=3072000 partial=0 ") for s in t.get("out",[])) and
            r.get("trailer_ack") and r.get("source_released") and r.get("baseline_back")
            and not r["errors"] and r.get("attempted")==([] if readonly else [1,0]) and r["unchanged"] and r["absent"]
            and not any(k.endswith("error") or k=="timeout" for k in v))
        v["done"]=stamp()
        path.write_text(json.dumps(v,separators=(",",":"))+"\n",encoding="ascii")
        print({k:val for k,val in v.items() if k not in ("player","tv","digest","dex","iec")})
        if r:
            print({k:r.get(k) for k in ("errors","attempted","baseline_back","renewals","cut_us",
                    "source_released","trailer_ack","unchanged","absent","log_error")})
            print("AC-3",sum(x and x[1:6]==["AC3",48000,"AC3",1,6] and x[7]==[2,2,0,0,0]
                       for x in r["stream"]),"of",len(r["stream"]))
    check(v["success"],"check evidence")

if __name__=="__main__":
    if len(sys.argv)==1:print(checked(program().encode()))
    elif sys.argv[3:] in (["pre"],["post"],["open-pre"],["open-post"]):read(*sys.argv[1:])
    elif len(sys.argv)==4 and re.fullmatch(r"(dolby|open)-[0-9]{2}",sys.argv[3]):play(*sys.argv[1:])
    else:raise SystemExit("choose a fixed control or a read")
