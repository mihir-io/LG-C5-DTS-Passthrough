"""The TV side of the HDMI switch comparison, streamed via stdin."""
import subprocess,json,os,time,re
def lg_app(method,number=None):
    if method not in ("getForegroundAppInfo","getAppInfo","launch"):raise ValueError("method")
    if method=="getForegroundAppInfo":
        args={}
    else:
        if number not in (1,2,3):raise ValueError("port")
        args={"id":"com.webos.app.hdmi"+str(number)}
    cmd="/usr/bin/luna-send -w 2200 -n 1 luna://com.webos.applicationManager/"+method+" '"+json.dumps(args,separators=(",",":"))+"'"
    p=subprocess.run(["/usr/bin/timeout","4","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
                     stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6)
    try:answer=json.loads(p.stdout)
    except ValueError:return dict(ok=False,problem="no reply")
    if not answer.get("returnValue"):return dict(ok=False,problem=str(answer.get("errorText","declined"))[:90])
    info=answer.get("appInfo",{})
    return dict(ok=True,id=answer.get("appId",answer.get("id",info.get("id",""))),title=info.get("title","")[:40])

def foreground():
    a=lg_app("getForegroundAppInfo")
    return a.get("id","") if a.get("ok") else ""

def menu_check():
    print(json.dumps(dict(front=lg_app("getForegroundAppInfo"),input1=lg_app("getAppInfo",1),
                           input2=lg_app("getAppInfo",2),driver=os.path.isdir("/sys/module/earc_route"),
                           sample=read_state())),flush=True)

def compare_inputs(codec,dwell=5,away=2,mat_mode=None,observe_input=None):
    """Always return to HDMI 1 after one intentional foreground change."""
    import signal
    resident=observe_input is not None and mat_mode=="resident-eim"
    if observe_input is not None:
        valid=codec in ("MAT","DTS","DTS_HD") if resident else mat_mode=="per-input" and codec=="MAT"
        if not valid or away not in (2,3) or dwell!=30:
            raise ValueError("per-input comparison")
    elif mat_mode is not None:
        if mat_mode not in ("stock","profile","loaded","isolated") or codec!="MAT" or away!=2 or dwell!=30:
            raise ValueError("TrueHD comparison")
    elif dwell not in (5,27):raise ValueError("switch duration")
    for sig in (signal.SIGHUP,signal.SIGPIPE):
        signal.signal(sig,signal.SIG_IGN)
    hd=codec=="DTS_HD"
    if not hd and codec not in ("MAT","PCM","NO_AUDIO") and not resident:raise ValueError("source")
    one="com.webos.app.hdmi1"
    if observe_input is None and away!=2 and not (away==3 and codec=="NO_AUDIO" and dwell==5):
        raise ValueError("unsupported secondary input")
    two="com.webos.app.hdmi"+str(away)
    start=NOW()
    v=dict(source=codec,start=start,rows=[],events=[],errors=[])
    if mat_mode:
        v.update(condition=mat_mode,monitor=[],outputs=[],faults=[],clock_samples=[],audio_trace=[])
    last_detail=0
    def detail():
        nonlocal last_detail
        if not mat_mode or NOW()-last_detail<920000:return
        last_detail=NOW()
        try:
            h=values("hdmi")
            path="/sys/module/earc_route"
            inode=os.stat(path).st_ino if os.path.isdir(path) else None
            v["monitor"].append([last_detail,inode,h.get("AudioData"),h.get("Codec"),h.get("SamplingRate")])
            v["clock_samples"].append([last_detail,h.get("HDMIConnected"),h.get("N"),h.get("CTS")])
            if observe_input is not None:observe_input(v,last_detail)
            # Store only audio events and fault classifications in this window.
            data=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,timeout=1).decode("ascii","replace")
            for line in data.splitlines():
                m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
                if not m:continue
                t=int(m[1])*1000000+int(m[2])
                if t<start:continue
                # Only retain the names of LG audio events and their numeric
                # fields. Ignore unrelated driver and application messages.
                match=re.search(r"\b(alsa_decoder_\w+|audio_hal_hdmi_\w+|audio_hal_earc_\w+|hdmi_audio_\w+|_cb_output_status|aud_input_\w+|audio_kdrv_\w+|_set_output)\b",line,re.I)
                if match and len(v["audio_trace"])<520:
                    args=re.findall(r"\b(?:\d{1,6}|MAT|TRUEHD|NO_AUDIO|EAC3|PCM|DTS_HD|DTS|HDMI_PORT[0-3])\b",line[match.end():],re.I)
                    item=[t,match[1],args[:12]]
                    if item not in v["audio_trace"]:v["audio_trace"].append(item)
                if "eARC Output Format" in line or ("_cb_output_status" in line and "ARC " in line):
                    item=[t,line[-145:]]
                    if item not in v["outputs"]:v["outputs"].append(item)
                if resident and "hd status codec=" in line and "accepted" in line:
                    item=[t,line[-155:]]
                    if item not in v["outputs"]:v["outputs"].append(item)
                error=re.search(r"Kernel panic|Oops:|BUG:|Unable to handle kernel|blocked for more than|earc_route: unloaded",line)
                if error and [t,error[0]] not in v["faults"]:v["faults"].append([t,error[0]])
        except (OSError,ValueError,KeyError,subprocess.SubprocessError):
            v["errors"].append("audio observation unavailable")
    def event(k,arg):
        v["events"].append([NOW(),k,arg])
    def mark_front():
        f=foreground()
        event("foreground",f if f in (one,two) else "other")
        return f
    def sample():
        try:
            state=read_state()
            v["rows"].append(state)
            detail()
            return state
        except (ValueError,KeyError,OSError):
            event("incomplete",True)
    def watch(until):
        while NOW()<until:
            sample()
            time.sleep(min(.20,max(0,(until-NOW())/1e6)))
    def select_port(n):
        t=NOW()
        event("request",n)
        try:
            ok=lg_app("launch",n).get("ok",False)
            event("launched",ok)
            if not ok:v["errors"].append("launch declined "+str(n))
            return t,ok
        except Exception:
            v["errors"].append("input request interrupted "+str(n))
            return t,False
    attempted=False
    try:
        if mark_front()!=one:raise ValueError("not on HDMI 1")
        watch(NOW()+1450000)
        if len(v["rows"])<4 or not all(x[1]==codec and x[3:5]==["HDMI_PORT3","1"] and
                x[8:10]==["On","0"] for x in v["rows"][-4:]):
            raise ValueError("required stream absent")
        if resident:
            rate="48000" if codec=="DTS" else "192000"
            if not all(x[2]==rate and x[7]=="0" and (codec!="MAT" or
                (x[5]=="TRUEHD" and x[10]=="6")) for x in v["rows"][-4:]):
                raise ValueError("encoded output not ready")
            if v["errors"] or v["faults"] or not v["monitor"] or not all(
                    m[1] is not None and m[2]=="1" for m in v["monitor"]):
                raise ValueError("resident or input not ready")
            hd=True
        elif mat_mode:
            hd=mat_mode in ("loaded","isolated")
            if not all(x[1:6]==["MAT","192000","HDMI_PORT3","1","TRUEHD"] and
                       x[7:11]==["0","On","0","6"] for x in v["rows"][-4:]):
                raise ValueError("TrueHD output not ready")
            if v["errors"] or v["faults"] or not v["monitor"]:raise ValueError("preflight health")
        if os.path.isdir("/sys/module/earc_route")!=hd:raise ValueError("driver changed")
        attempted=True
        t,ok=select_port(away)
        if ok:
            watch(t+1700000)
            if mark_front()!=two:v["errors"].append("HDMI "+str(away)+" unconfirmed")
            watch(t+dwell*1000000)
    except Exception as e:v["errors"].append(str(e)[:80])
    finally:
        if attempted:
            t,ok=select_port(1)
            watch(t+1750000)
            if mark_front()!=one:
                watch(t+3200000)
                if mark_front()!=one:
                    select_port(1)
                    watch(NOW()+1800000)
            v["back"]=mark_front()==one
            watch(t+12500000)
            v["final"]=mark_front()==one
            v["driver_after"]=os.path.isdir("/sys/module/earc_route")
        v["end"]=NOW()
    if observe_input is not None:return v
    print(json.dumps(v,separators=(",",":")),flush=True)
