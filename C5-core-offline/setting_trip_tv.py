"""TV-side one-shot sound menu change and restore, with no device files."""
import signal
PATHS={"auto":("soundOutputDigital","passThrough","auto"),
       "optical":("soundOutput","external_arc","external_optical")}
def write_menu(k,x):
    allowed={"soundOutputDigital":("auto","passThrough"),
             "soundOutput":("external_optical","external_arc"),
             "prevSoundOutput":("tv_external_speaker",)}
    if x not in allowed.get(k,()):raise ValueError("unexpected menu change")
    a=sound_luna("setSystemSettings",{"category":"sound","settings":{k:x}})
    return bool(a.get("returnValue"))
def trip_owner(dest,path,menu,dwell):
    k,normal,away=PATHS[path]
    events=[]
    problems=[]
    def point(label,value):
        events.append([NOW(),label,value])
    def observation(label):
        m=sound_items()
        point(label,[m.get(k),m.get("prevSoundOutput")])
        return m
    def restore():
        for _ in range(3):
            try:
                m=observation("readback")
                if m.get(k)==normal:return
                if m.get(k) not in (None,away):
                    problems.append("unexpected value, preserving user selection")
                    return
            except Exception:pass
            try:
                point("return",normal)
                point("return_reply",write_menu(k,normal))
            except Exception as e:problems.append("restore "+type(e).__name__)
            time.sleep(.75)
        if observation("last")[k]!=normal:problems.append("return missing")
    try:
        t=NOW()
        point("request",away)
        if not write_menu(k,away):raise ValueError("declined")
        point("reply",True)
        time.sleep(.70)
        m=observation("target")
        if m.get(k)!=away:raise ValueError("not selected")
        time.sleep(max(0,(t+dwell*1000000-NOW())/1e6))
    except Exception as e:problems.append("first request "+str(e)[:52])
    finally:
        try:
            restore()
            time.sleep(.92)
            after=observation("settled")
            # Only undo history changed to one of the two outputs we just selected.
            if (k=="soundOutput" and after.get(k)==normal and menu.get("prevSoundOutput")=="tv_external_speaker"
                    and after.get("prevSoundOutput") in (normal,away)):
                point("history",write_menu("prevSoundOutput",menu["prevSoundOutput"]))
                time.sleep(.4)
                after=observation("history_check")
            if after!=menu:problems.append("review returned sound properties")
        except Exception as e:problems.append("restore check "+type(e).__name__)
        os.write(dest,json.dumps([events,problems]).encode()+b"\n")
        os.close(dest)

def sound_trip(path,codec,baseline,dwell=5):
    import select
    if dwell not in (5,22):raise ValueError("menu duration")
    for sig in (signal.SIGPIPE,signal.SIGHUP):signal.signal(sig,signal.SIG_IGN)
    hd=codec=="DTS_HD"
    r=dict(start=NOW(),source=codec,path=path,rows=[],events=[],errors=[])
    def sample():
        try:r["rows"].append(read_state())
        except (KeyError,ValueError,OSError):r["errors"].append("incomplete audio status")
    def watch(until):
        while NOW()<until:
            sample()
            time.sleep(min(.205,max(0,(until-NOW())/1e6)))
    try:
        k,a,b=PATHS[path]
        if codec not in ("MAT","DTS_HD","NO_AUDIO") or foreground()!="com.webos.app.hdmi1":raise ValueError("input")
        rate="0" if codec=="NO_AUDIO" else "192000"
        r["before"]=before=sound_items()
        if before!=baseline or before[k]!=a or before["eArcSupport"]!="on" or before["soundOutput"]!="external_arc":
            raise ValueError("initial sound settings")
        if not {a,b}<=set(choices(k)) or before["prevSoundOutput"] not in choices("prevSoundOutput"):
            raise ValueError("menu selection unavailable")
        watch(NOW()+1400000)
        if len(r["rows"])<5 or not all(x[1:5]==[codec,rate,"HDMI_PORT3","1"] and
                x[8:10]==["On","0"] for x in r["rows"][-5:]):raise ValueError("expected stream absent")
        if os.path.isdir("/sys/module/earc_route")!=hd:raise ValueError("driver changed")
        rd,wr=os.pipe()
        child=os.fork()
        if not child:
            try:
                os.close(rd)
                trip_owner(wr,path,before,dwell)
            finally:os._exit(0)
        os.close(wr)
        t=NOW()
        watch(t+dwell*1000000+16800000)
        if not select.select([rd],[],[],8)[0]:raise ValueError("menu timeout")
        ev,problems=json.loads(os.read(rd,4096))
        os.close(rd)
        os.waitpid(child,0)
        r["events"]=ev
        r["errors"].extend(problems)
        r["after"]=sound_items()
        r["back"]=r["after"]==before
        r["final"]=foreground()=="com.webos.app.hdmi1"
        r["driver_after"]=os.path.isdir("/sys/module/earc_route")
        sample()
    except Exception as e:r["errors"].append(str(e)[:92])
    r["end"]=NOW()
    print(json.dumps(r,separators=(",",":")),flush=True)
