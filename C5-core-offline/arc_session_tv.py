"""One finite HDMI 3 DTS core attempt. The independent owner handles all profile restoration."""
def progress(tag, payload=None):
    print(json.dumps([tag,CLOCK(),payload],separators=(",",":")),flush=True)


def advance(tag, payload, seconds):
    progress(tag,payload)
    require(select.select([0],[],[],seconds)[0] and os.read(0,1)==b"K","cancelled at "+tag)


def cleanup_profile(cmd, report):
    # No dependency on the laptop, the main session or a live SSH reader.
    r = dict(restored=False,requests=0)
    try:
        r["requested"] = bool(select.select([cmd],[],[],65)[0] and os.read(cmd,1)==b"R")
        if not r["requested"]:
            try:
                arc_back()
            except Exception as exc:
                r["input_error"] = str(exc)[:90]
        try:
            deadline = CLOCK()+44000000
            while not audio_absent() and CLOCK()<deadline:
                time.sleep(.2)
        finally:
            if GUARDED:
                model_restore()
        require(audio_absent(),"driver still loaded")
        require(profile()==ORIGINAL and db_digest()==BASELINE["db"],"model restore")
        if globals().get("LIMIT_TEST"):
            return finish_limits(r)
        link = edid_digest(3)
        if AUTO and link==TARGET:
            # webOS computes its ARC proposals on input selection, even when
            # the model has already returned to stock. Let LG undo this once.
            require(foreground()=="com.webos.app.hdmi1" and
                    identity_services()==BASELINE["services"] and
                    luna_audio("getARCState").get("arcActivation")=="ARC" and
                    edid_digest(1) in (LINKS[0],AUTO["hdmi1"]) and
                    edid_digest(2)==AUTO["links"][1], "unexpected topology on return")
            r["cycle"]=True
            try:
                require(lg_app("launch",3)["ok"],"stock HDMI 3")
                time.sleep(4.5)
            finally:
                arc_back()
            time.sleep(2.1)
            link=edid_digest(3)
        require(link in (LINKS[2],TARGET),"changed HDMI 3 owner")
        if not AUTO and link==TARGET:
            require(edid_records()==BASELINE["controls"] and identity_services()==BASELINE["services"],
                    "input policy changed")
            r["requests"] += 1
            service_update(3,BLOCKS[ORIGINAL],True)
            time.sleep(2.1)
        r["restored"] = (edid_digest(3)==LINKS[2])
    except BaseException as e:
        r["error"] = str(e)[:112]
    finally:
        try:
            send_result(report,r)
        finally:
            os._exit(0)


def start_cleanup():
    read,write = os.pipe()
    reply,result = os.pipe()
    child = os.fork()
    if child==0:
        os.close(write)
        os.close(reply)
        try:
            cleanup_profile(read,result)
        finally:
            os._exit(1)
    os.close(read)
    os.close(result)
    return child,write,reply


def complete_cleanup(guard):
    pid,cmd,reply = guard
    try:
        try:
            os.write(cmd,b"R")
        except OSError:
            pass
        finally:
            os.close(cmd)
        return receive_result(reply,56)
    finally:
        os.close(reply)
        os.waitpid(pid,0)


def arc_listen(r, owner, active_links, model, db):
    require(lg_app("launch",3)["ok"],"HDMI 3 request")
    r["switch"] = CLOCK()
    deadline = CLOCK()+4200000
    while foreground()!="com.webos.app.hdmi3":
        require(CLOCK()<deadline,"HDMI 3 not selected")
        time.sleep(.12)
    if AUTO:
        # Allow the Yamaha input name to clear before generating audio.
        if globals().get("LIMIT_TEST"):
            apply_limits(r,owner,db)
        else:
            time.sleep(5.4)
        active_links = AUTO["links"]
        r["regenerated"] = arc_snapshot()
        r["initial_stats"] = read_counters()
        advance("settled",[r["regenerated"],check_active(True)],6)
        time.sleep(.65)
    else:
        time.sleep(.68)
    r["active"] = checked_snapshot(3,owner,active_links,model,db)
    if globals().get("LIMIT_TEST") in ("auto","speaker"):
        return watch_setting(r,owner,db)
    if globals().get("ARC_SWITCH"):
        return watch_switch(r,owner,db)
    frames, log = r["frames"], r["log"]
    first = CLOCK()
    last_check = 0
    end = first + 7800000
    if AUTO:
        end = min(first+13600000, r["regenerated"]["end"]+17800000,
                  r["driver"]["window"]+28100000)
    while CLOCK()<end:
        f = arc_frame(3)
        frames.append(f)
        require(f["arc_on"]=="1" and f["owner"]==owner and f["edid"]==TARGET and
                f["hdmi"][2] in ("PCM","NO_AUDIO","DTS"),"unexpected signal")
        arc_path_check(f["outputs"])
        if CLOCK()-last_check > 560000:
            last_check=CLOCK()
            check_active(False)
            for line in audio_events():
                if line not in log:
                    log.append(line)
            progress("running")
        require(not select.select([0],[],[],.18)[0],"source or controller interrupted")
    r["last"] = checked_snapshot(3,owner,active_links,model,db)
    r["stats"] = check_active(False)
    for line in audio_events():
        if line not in log:
            log.append(line)
    r["read_at"] = CLOCK()


def arc_run(driver):
    global AUDIT_START
    AUDIT_START=CLOCK()
    r = dict(errors=[],hold=[],log=[],frames=[])
    guard = None
    lease = None
    def note(kind, e):
        r["errors"].append(kind+" "+type(e).__name__+" "+str(e)[:118])
    try:
        # Use the same unmuted PCM policy as the tested VideoSession.
        driver.expected_mute = 0
        initial = arc_preflight()
        advance("baseline",initial,5)
        r["base"] = driver.prepare(r)
        compare(r["base"],snapshot(),driver.expected_mute)
        driver.vlc = True   # Existing one-shot 36 s driver deadline. No loop.
        if GUARDED:
            model_prepare()
        guard = start_cleanup()
        if GUARDED:
            model_set(TRIAL)
            time.sleep(.85)
        model, db = (TRIAL,CHANGED_DB) if GUARDED else (ORIGINAL,BASELINE["db"])
        s = arc_snapshot()
        arc_link(s,1)
        advance("policy",s,3)
        # The controller has independently verified all four ports, model,
        # control records and the original LG service instances.
        require(edid_digest(3)==LINKS[2] and s["model"]==model and s["db"]==db,
                "input or profile changed")
        active_links = [hashlib.sha256(bytes.fromhex(v)).hexdigest() for v in s["ports"]]
        if not AUTO:
            service_update(3,BLOCKS[TRIAL],True)
            time.sleep(2.1)
            active_links[2] = TARGET
            advance("advertised",checked_snapshot(1,0,active_links,model,db),6)
        require(CLOCK()-initial["end"]<26000000,"setup expired")
        driver.enter(r["base"],r)
        owner = r["owner"] = arc_owner()
        require(owner>0,"missing audio owner")
        advance("waiting" if AUTO else "opened",
                [checked_snapshot(1,owner,active_links,model,db),check_active(True)],6)
        lease = arc_lease()
        arc_listen(r,owner,active_links,model,db)
    except BaseException as e:
        note("trial",e)
    finally:
        if lease:
            pid,fd = lease
            try:
                arc_back()
                os.write(fd,b"D")
            except BaseException as e:
                note("HDMI 1",e)
            finally:
                os.close(fd)
                r["lease"] = os.waitpid(pid,0)[1]
        try:
            progress("stop")
        except Exception:
            pass
        try:
            if driver.folder:
                driver.finish(r)
                # Original owner also computes an HDMI 1-only score. HDMI 3
                # uses its own decoder slot, event and counter checks.
                for field in ("scope","event5"):
                    r["driver"].pop(field,None)
        except BaseException as e:
            note("driver",e)
        if guard:
            try:
                r["cleanup"] = complete_cleanup(guard)
            except BaseException as e:
                note("profile",e)
        try:
            r["after"] = arc_snapshot()
        except BaseException as e:
            note("after",e)
        progress("done",r)
