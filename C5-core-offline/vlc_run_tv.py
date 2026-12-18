"""One attended DTS core stream. No mixer operations."""
EXTENDED_CORE=True
class VideoSession(EarcSession):
    vlc=True
    expected_mute=0

def ack(code,seconds):
    return bool(select.select([0],[],[],seconds)[0] and sys.stdin.buffer.readline(4)==code+b"\n")

def listen(r):
    # The Onn stops the clip independently. Loss of stdin never counts as
    # successful source return. Preserve its allotted time on disconnect.
    t=r["driver"]["window"]
    finish=t+33000000
    rows=r["samples"]=[]
    events=r["log"]=[]
    seen=set()
    stop=False
    try:
        notify("active",True)
        while CLOCK()<finish:
            delay=min(.78,max(0,(finish-CLOCK())/1e6))
            if select.select([0],[],[],delay)[0]:
                r["source_done"]=sys.stdin.buffer.readline(4)==b"F\n"
                break
            try:
                s=read_state()
                rows.append(s)
                require(s[8:10]==["On","0"],"eARC or output mute changed")
                check_active(False)
            except (ValueError,KeyError,OSError) as e:
                if not stop:
                    stop=True
                    r["errors"].append(str(e)[:80])
                    notify("stop",True)
            try:
                for line in audio_events():
                    m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
                    if m and int(m[1])*1000000+int(m[2])>=t and line not in seen:
                        seen.add(line)
                        if len(events)<180:events.append(line)
            except Exception as e:r["log_error"]=str(e)[:80]
    finally:
        if not r.get("source_done"):
            time.sleep(max(0,(finish-CLOCK())/1e6))
            r["errors"].append("no confirmed source return")

def clip(driver,window,temporary,profile_pipe):
    r=dict(errors=[],hold=[])
    try:
        require(ack(b"P",13),"Onn not ready")
        require(profile_snapshot(TRIAL)==temporary,"temporary profile changed")
        r["base"]=driver.prepare(r)
        require(CLOCK()-window<12500000,"insufficient profile time")
        driver.enter(r["base"],r)
        if globals().get("VLC_REPEAT",False):repeat_listen(r,driver,profile_pipe)
        else:listen(r)
    except BaseException as e:r["errors"].append(str(e)[:100])
    finally:
        try:
            driver.finish(r)
            r["return_pcm"]=preview()["samples"]
        except BaseException as e:r["errors"].append(str(e)[:100])
    return r

def vlc_trial(driver):
    for sig in (signal.SIGHUP,signal.SIGINT,signal.SIGTERM):signal.signal(sig,signal.SIG_IGN)
    baseline=preflight()
    notify("base",baseline)
    require(ack(b"H",14),"no home acknowledgement")
    a,b=os.pipe()
    c,d=os.pipe()
    pid=os.fork()
    if not pid:
        try:
            os.close(b)
            os.close(c)
            profile_owner(baseline["before"],a,d,True)
        finally:os._exit(2)
    os.close(a)
    os.close(d)
    first=None
    try:
        first=receive_result(c,72)
        require(first.get("ready") and first["ready_us"]<47000000,"profile not ready")
        window=CLOCK()
        notify("profile",first)
        result=clip(driver,window,first["temporary"],b)
        notify("core",result)
    except BaseException as e:
        try:notify("reason",str(e)[:110])
        except OSError:pass
    finally:
        try:
            if first and first.get("ready"):os.write(b,b"R")
        except OSError:pass
        os.close(b)
        final=first if first and "profile_end" in first else receive_result(c,132)
        os.close(c)
        os.waitpid(pid,0)
        notify("end",final["profile_end"])
