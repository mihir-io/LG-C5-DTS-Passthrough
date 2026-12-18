"""On-device foreground rollback plus HDMI and eARC observations for one run."""
import select,signal
MOD="/sys/module/earc_route"
def live_id():
    return os.stat(MOD).st_ino if os.path.isdir(MOD) else 0
def accept_count():
    return int(raw(MOD+"/parameters/hd_status_accepts")) if live_id() else 0
def selected_audio():
    row=read_state()
    d=values("adec.p0")
    if d.get("Start")=="1":
        require(d.get("Connect")=="HDMI_PORT1","unexpected HDMI source")
        row[3:8]=[d[k] for k in ("Connect","Start","CurCodec","SrcChannel","Mute")]
    return row
def back_home():
    if foreground()==LG3:
        require(lg_app("launch",1)["ok"],"HDMI 1 request")
    end=CLOCK()+6500000
    while CLOCK()<end:
        if foreground()==LG1 and pcm_ok(snapshot()):return
        time.sleep(.32)
    raise ValueError("HDMI 1 / NHK did not settle")
def lease():
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(wr)
        try:
            if select.select([rd],[],[],51)[0] and os.read(rd,1)==b"D":os._exit(0)
            back_home()
            os._exit(2)
        except BaseException:os._exit(3)
    os.close(rd)
    return pid,wr
def signal_sample(r):
    t=CLOCK()
    h=values("hdmi")
    dec=[]
    for n in ("adec.p0","adec.p1","adec.p2","adec.p3"):
        if os.path.isfile("/proc/lgtv-driver/audio/"+n):
            d=values(n)
            dec.append([n]+[d.get(k) for k in ("Connect","Start","Mute","CurCodec","SrcChannel","Open")])
    r.setdefault("decoders",[]).append([t,dec])
    a=luna_audio("getARCState")
    r["signal"].append([t,live_id(),accept_count(),edid_digest(3),a.get("arcActivation")]+
         [h.get(k) for k in ("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate")])
    for item in audio_events():
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",item)
        if m and int(m[1])*1000000+int(m[2])>=r["start"] and item not in r["out"]:r["out"].append(item)
def watch_route(r,seconds):
    end=CLOCK()+int(seconds*1e6)
    while CLOCK()<end:
        row=selected_audio()
        r["rows"].append(row)
        if not r["signal"] or row[0]-r["signal"][-1][0]>=630000:signal_sample(r)
        require(live_id()==r["instance"],"driver instance changed")
        if select.select([0],[],[],.145)[0] and os.read(0,1)!=b"K":raise ValueError("controller stopped")
def test_input():
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGPIPE,signal.SIG_IGN)
    system_check()
    r=dict(start=CLOCK(),instance=live_id(),signal=[],out=[],rows=[],errors=[],codec=CODEC,path=PATH)
    require((CODEC=="PCM")==audio_absent() and foreground()==LG1 and pcm_ok(snapshot()),"baseline")
    r["before"]=controls()
    require(r["before"]["services"]==REF["services"] and r["before"]["menu"]==REF["menu"]
        and all(r["before"][k]==v for k,v in PROFILE.items()),"unexpected pre-switch profile")
    pid,fd=lease()
    try:
        signal_sample(r)
        r["switch"]=CLOCK()
        require(lg_app("launch",3)["ok"],"HDMI 3 request")
        watch_route(r,3.4)
        r["front"]=foreground()
        r["menu"]=sound_items()
        r["hdmi"]={k:v for k,v in values("hdmi").items() if len(v)<32}
        require(r["front"]==LG3,"HDMI 3 selection")
        if PATH=="listen":watch_route(r,4 if CODEC=="PCM" else 9)
        else:change_and_return(r)
        signal_sample(r)
        r["final"]=selected_audio()
        r["profile3"]=[edid_digest(3),live_id(),accept_count()]
    except Exception as e:r["errors"].append(str(e)[:118])
    finally:
        try:
            r["return"]=CLOCK()
            back_home()
            os.write(fd,b"D")
        except Exception as e:r["errors"].append("home "+str(e)[:85])
        finally:
            os.close(fd)
            r["guard"]=os.waitpid(pid,0)[1]>>8
        try:
            r["restored"]=read_state()
            r["after"]=controls()
        except Exception as e:r["errors"].append(str(e)[:90])
    print(json.dumps(r,separators=(",",":")),flush=True)
test_input()
