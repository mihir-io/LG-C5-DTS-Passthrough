"""Local deadlines for repeating cues or a supervised manual playback session.
A lost source or TV connection cannot sustain the next interval."""
VLC_REPEAT=True

def repeat_release(fd,initial,driver):
    start=CLOCK()
    limit=float("inf") if globals().get("VLC_MANUAL",False) else start+(636 if driver else 662)*1000000
    deadline=start+int(initial*1000000)
    # Each exchange leases at most 30 / 46 seconds from this instant.
    # Queued messages cannot build up extra time, including in manual mode.
    while CLOCK()<deadline:
        if not select.select([fd],[],[],max(0,(deadline-CLOCK())/1e6))[0]:break
        data=os.read(fd,1)
        if data==b"R":return data
        if data!=b"K":
            # The Onn stops within 11 s of its last renewal, even on EOF.
            time.sleep(max(0,(deadline-CLOCK())/1e6))
            break
        deadline=min(limit,max(deadline,CLOCK()+(30 if driver else 46)*1000000))
    return b""

def switch_sample(state,row,now):
    # The stock C5 can retain HDMI_PORT3 while HDMI 2 is in the foreground.
    # Allow a stopped decoder, or a brief stale codec on HDMI 1, without
    # tearing down the HDMI profile. Never accept audio from a second port.
    codec,port,started=row[1],row[3],row[4]
    require(row[8:10]==["On","0"],"eARC or output mute changed")
    primary=port=="HDMI_PORT3"
    silent=codec in ("UNKNOWN","NO_AUDIO")
    require(primary or (port in ("UNKNOWN","HDMI_PORT2") and silent and started=="0"),
            "source changed")
    live=primary and started=="1" and not silent
    gap=state.get("gap")
    if gap is not None:
        require(now-gap<20000000,"source return timed out")
    if live:
        if gap is not None:
            state["transitions"].append([now,"resumed",port,codec,now-gap])
            state.pop("gap")
        state["compressed"]=codec in ("DTS","DTS_HD","DTS_HD_HRA","MAT")
    elif gap is None and (not primary or state.get("compressed",False)):
        state["gap"]=now
        state["transitions"].append([now,"suspended",port,codec,0])

def repeat_listen(r,driver,profile_pipe):
    start=r["driver"]["window"]
    manual=globals().get("VLC_MANUAL",False)
    latest=float("inf") if manual else start+628000000
    finish=start+33000000
    rows=r["samples"]=[]
    events=r["log"]=[]
    seen=set()
    stop=False
    pending=False
    hd=manual and globals().get("VLC_MA",False)
    resident=hd and globals().get("VLC_RESIDENT",False)
    if resident:
        tracker=resident_start(r)
    elif hd:
        r["source_state"]={"transitions":[]}
        optical={}
        pause_until=0
    last=start
    n=0
    try:
        notify("active",True)
        while CLOCK()<finish:
            interval=resident_poll(tracker,CLOCK()) if resident else .78
            delay=min(interval,max(0,(finish-CLOCK())/1e6))
            renew=False
            if select.select([0],[],[],delay)[0]:
                cmd=sys.stdin.buffer.readline(4)
                if cmd==b"F\n":
                    r["source_done"]=True
                    break
                if not cmd:break
                if hd and not resident and cmd==b"I\n" and not stop:
                    pause_until=CLOCK()+6000000
                    continue
                if hd and not resident and cmd==b"O\n":
                    require(not stop and not optical and rows and rows[-1][1:5]==
                            ["DTS_HD","192000","HDMI_PORT3","1"] and rows[-1][8:10]==["On","0"],
                            "not a live HDMI 1 DTS-HD stream")
                    optical["armed"]=CLOCK()
                    r["optical"]=optical
                    notify("optical_ready",optical["armed"])
                    continue
                require(cmd==b"K\n" and pending,"invalid player message")
                renew=not stop and CLOCK()-last<4500000
                pending=False
            try:
                s=read_state()
                rows.append(s)
                counters=check_active(False)
                if resident:
                    resident_sample(r,tracker,s,counters)
                elif hd:
                    normal=output_guard(optical,s,CLOCK(),sound_items)
                else:require(s[8:10]==["On","0"],"eARC or output mute changed")
                if manual:
                    if hd and not resident:
                        if normal:
                            switch_sample(r["source_state"],s,CLOCK())
                            now=CLOCK()
                            if pause_until>now and confirm_paused_source(r["source_state"],s,now):
                                pause_until=0
                                notify("idle_ack",now)
                    elif not resident:
                        require(s[3]=="HDMI_PORT3" or s[1]=="NO_AUDIO","source changed")
                    if len(rows)==1 or rows[-2][1]!=s[1]:
                        notify("format",[s[0],s[1],s[2],counters["input_starts"]])
                    if len(rows)>2400:del rows[:300]
                elif CLOCK()-start>10000000 and not stop and renew:
                    require(s[1:5]==["DTS","48000","HDMI_PORT3","1"],"DTS input interrupted")
            except (ValueError,KeyError,OSError,subprocess.SubprocessError) as e:
                if not stop:
                    r["errors"].append(str(e)[:80])
                    r["stop_clock"]=CLOCK()
                    stop=True
                    notify("stop",True)
            if not stop and renew and CLOCK()<latest-20000000:
                os.write(profile_pipe,b"K")
                os.write(driver.cmd,b"K")
                finish=min(latest,max(finish,CLOCK()+23000000))
                n+=1
                r["renewals"]=n
                notify("renewed",n)
            try:
                for line in (audio_events(r["resident"]) if resident else audio_events()):
                    m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
                    if m and int(m[1])*1000000+int(m[2])>=start and line not in seen:
                        seen.add(line)
                        if len(events)<180:events.append(line)
                        if globals().get("VLC_MA",False) and ("hd status codec=" in line
                                or "eARC Output Format" in line or "hd name codec=" in line):
                            notify("audio_event",line)
            except Exception as e:
                r["log_error"]=str(e)[:80]
                if resident and not stop:
                    r["errors"].append("health monitor declined")
                    r["stop_clock"]=CLOCK()
                    stop=True
                    notify("stop",True)
            if not stop and not pending and CLOCK()-last>=3000000 and CLOCK()<latest-20000000:
                pending=True
                last=CLOCK()
                notify("tick",n+1)
    finally:
        if not r.get("source_done"):
            time.sleep(max(0,(finish-CLOCK())/1e6))
            r["errors"].append("no confirmed source return")
