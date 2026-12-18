"""One temporary menu change. Only its owner can issue the outbound and return requests."""
def menu_write(key,value,base):
    k,normal,away=MENU_TRIP
    history=(k=="soundOutput" and key=="prevSoundOutput" and value==base[key] and
             value in ("tv_speaker","external_arc","tv_external_speaker"))
    require((k==key and value in (normal,away)) or history,"wrong menu action")
    reply=sound_luna("setSystemSettings",dict(category="sound",settings={key:value}))
    require(reply.get("returnValue") is True,"menu request declined")


def trip_child(fd,old):
    k,normal,away=MENU_TRIP
    events=[]
    errors=[]
    def note(action,data):
        events.append([CLOCK(),action,data])
    try:
        require(foreground()==LG3 and option_values()==old,"menu changed")
        start=CLOCK()
        note("requested",away)
        menu_write(k,away,old)
        time.sleep(.87)
        m=option_values()
        note("selected",m)
        require(m[k]==away,"unconfirmed setting")
        time.sleep(max(0,(start+3300000-CLOCK())/1e6))
    except BaseException as e:
        errors.append(str(e)[:85])
    finally:
        for attempt in range(4):
            try:
                m=option_values()
                if m[k]==normal:break
                require(m[k]==away and foreground()==LG3,"unexpected user setting")
                note("return",normal)
                menu_write(k,normal,old)
            except Exception as e:note("retry",str(e)[:65])
            time.sleep(.55)
        try:
            time.sleep(.65)
            m=option_values()
            if k=="soundOutput" and m[k]==normal and m["prevSoundOutput"]!=old["prevSoundOutput"]:
                require(m["prevSoundOutput"] in (normal,away),"other speaker selected")
                menu_write("prevSoundOutput",old["prevSoundOutput"],old)
                time.sleep(.45)
                m=option_values()
            note("settled",m)
            require(m==old,"audio settings changed")
        except Exception as e:errors.append(str(e)[:85])
        send_result(fd,dict(events=events,errors=errors))


def watch_setting(r,owner,db):
    deadline=r["driver"]["window"]+31100000
    k,normal,away=MENU_TRIP
    w=r["setting"]=dict(transition=[],repairs=[],beats=[],gaps=[])
    def beat(label):
        require(arc_owner()==owner and not select.select([0],[],[],0)[0],"controller or driver lost")
        c=check_active(False)
        # webOS can start an input with the old DTS label but no payload
        # during each handshake. A decoder start never proves output.
        # Allow one such start for loss, one for a measured EDID repair
        # and one on the confirmed return of the source. check_active()
        # still enforces per-interval limits. Only two output locks count.
        gaps=bool(w["gaps"])
        repaired=bool(w["repairs"])
        resuming="ready" in r.get("back",{})
        require(c["input_starts"]<=1+gaps+repaired+resuming and
                c["hd_status_accepts"]<=1+resuming,"unexpected repeat")
        w["beats"].append([CLOCK(),c])
        for line in audio_events():
            if line not in r["log"]:r["log"].append(line)
        progress(label)
        return c
    def read(frames,changing):
        f=arc_frame(3)
        f["input1"]=edid_digest(1)
        frames.append(f)
        if changing and (f["hdmi"][1]!="1" or "0" in f["hdmi"][3:]):
            if not w["gaps"] or w["gaps"][-1][1]!=f["edid"]:
                w["gaps"].append([f["begin"],f["edid"]])
        require(f["owner"]==owner and f["outputs"][1][:3]==["0","0","0"] and
                f["outputs"][3][0]=="Off" and f["hdmi"][2] in ("PCM","DTS","NO_AUDIO"),
                "unexpected device or format")
        if not changing:
            require(f["arc_on"]=="1" and f["edid"]==TARGET and f["input1"]==CORE_LINKS[0],
                    "wrong steady profile")
            arc_path_check(f["outputs"])
        return f
    def watch(frames,end,changing=False):
        while CLOCK()<end:
            read(frames,changing)
            if not w["beats"] or CLOCK()-w["beats"][-1][0]>450000:
                beat("transition" if changing else "running")
            require(not select.select([0],[],[],.13)[0],"cancelled")
    watch(r["frames"],CLOCK()+3550000)
    beat("running")
    r["last"]=checked_snapshot(3,owner,AUTO["links"],TRIAL,db)
    r["stats"]=beat("running")
    r["read_at"]=CLOCK()
    slot=arc_window(r["frames"],3,"DTS",owner,TARGET)
    arc_event(r["log"],r["regenerated"]["end"],r["last"]["end"],"DTS",slot)
    require(r["stats"]["input_starts"]==r["stats"]["hd_status_accepts"]==1,"first lock missing")
    old=w["old"]=option_values()
    require(old[k]==normal and old["soundOutput"]=="external_arc" and old["eArcSupport"]=="on" and
            old["inputAudioFormatHDMI3"]=="bitstream" and old["soundOutputDigital"]=="passThrough"
            and {normal,away}<=set(choices(k)) and option_ui().get(k,[False,False])[1],
            "setting unavailable")
    if k=="soundOutput":
        require(old["prevSoundOutput"] in ("tv_speaker","external_arc","tv_external_speaker") and
                old["prevSoundOutput"] in choices("prevSoundOutput"),"unknown output history")
    require(deadline-CLOCK()>11800000,"not enough time for a menu change")
    beat("running")
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(rd)
        try:trip_child(wr,old)
        finally:os._exit(0)
    os.close(wr)
    try:
        while not select.select([rd],[],[],0)[0] and CLOCK()<deadline-4500000:
            watch(w["transition"],CLOCK()+225000,True)
    finally:
        try:
            w["result"]=receive_result(rd,14)
        finally:
            os.close(rd)
            w["status"]=os.waitpid(pid,0)[1]
    require(w["status"]==0 and not w["result"]["errors"] and option_values()==old and
            foreground()==LG3,"menu recovery incomplete")
    start=next(x[0] for x in w["result"]["events"] if x[1]=="return")
    b=r["back"]=dict(request=start,frames=[])
    # The menu value can lead the physical ARC handshake. Require both.
    while True:
        beat("transition")
        w["returned"]=s=arc_snapshot()
        if s["state"]==AUTO["state"] and s["sample"]["arc_on"]=="1" and s["info"]==AUTO["info"]:
            break
        require(CLOCK()<deadline-5800000,"ARC did not return")
        watch(w["transition"],CLOCK()+300000,True)
    arc_link(s,3,owner,regenerated=True)
    require(s["db"]==db and all(s[key]==AUTO[key] for key in
            ("controls","services","cache","menu")),"unrelated change")
    links=links_of(s)
    require(links[1::2]==AUTO["links"][1::2],"other ports changed")
    for p in (3,1):
        if links[p-1]!=CORE_LINKS[p-1]:
            require(CLOCK()<deadline-5900000,"too late to restore source")
            restrict_source(p,links[p-1])
            w["repairs"].append([p,CLOCK()])
    if w["repairs"]:
        watch(w["transition"],CLOCK()+2100000,True)
    w["final_menu"]=option_values()
    require(w["final_menu"]==old and CLOCK()<deadline-3800000,"late or changed return")
    checked_snapshot(3,owner,AUTO["links"],TRIAL,db)
    beat("transition")
    advance("resume",None,4.5)
    b["ready"]=CLOCK()
    require(deadline-CLOCK()>2500000,"expired source window")
    # The speaker handshake took about two seconds from source ready to
    # unmuted DTS. Leave room for the full 2.3 s steady window beyond it.
    # Keep the driver's independent 36 s removal deadline unchanged.
    watch(b["frames"],min(deadline-400000,CLOCK()+5500000))
    b["last"]=checked_snapshot(3,owner,AUTO["links"],TRIAL,db)
    b["stats"]=beat("running")
    b["read_at"]=CLOCK()
    require(CLOCK()<deadline+600000,"driver time limit")
    arc_window(b["frames"],3,"DTS",owner,TARGET)
