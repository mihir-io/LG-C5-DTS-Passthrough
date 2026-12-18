"""Temporary C5 resident session. Observe LG's routing, never change it.
Only inconsistent transitions have a deadline. Healthy idle states do not.
The PC, source and local driver owners retain their independent safety leases.
"""
VLC_RESIDENT=True

def resident_classify(state,row,menu,front,now):
    codec,port,started=row[1],row[3],row[4]
    arc,mute=row[8:10]
    output,digital,enabled=menu
    require(arc in ("On","Off") and mute in ("0","1") and started in ("0","1"),"invalid audio flags")
    require(enabled=="on" and digital in ("passThrough","auto","pcm"),"unexpected sound setting")
    require(output in ("external_arc","external_optical"),"unexpected sound output")
    require(front in ("1","2","3","4","other"),"input status missing")
    quiet=codec in ("NO_AUDIO","UNKNOWN","DEFAULT") or started=="0"
    # HDMI 1 is port 3 on this board. It can stay attached but stopped while
    # HDMI 2 is foreground. Do not infer the selected input from Connect alone.
    inactive=port=="UNKNOWN" or port in ("HDMI_PORT0","HDMI_PORT1","HDMI_PORT2")
    require(port=="HDMI_PORT3" or (inactive and started=="0" and quiet
            and codec in ("UNKNOWN","NO_AUDIO","DEFAULT")),"unverified live decoder")
    if output=="external_optical":
        require(mute=="1","ARC active on optical")
        if arc=="Off":
            require(codec in ("NO_AUDIO","UNKNOWN","PCM","DEFAULT"),"encoded audio with eARC off")
            state["saw_optical"]=True
            phase="optical"
        else:
            phase="leaving ARC"
    elif arc=="On" and mute=="0":
        state["saw_optical"]=False
        if front!="1" or port!="HDMI_PORT3":phase="away"
        elif quiet:phase="idle"
        elif codec=="DTS":phase="DTS core"
        elif codec in ("DTS_HD","DTS_HD_HRA"):phase="DTS-HD"
        else:phase="other audio"
    else:
        require(state.get("saw_optical",False),"unexpected eARC or output mute change")
        require(codec in ("NO_AUDIO","UNKNOWN","DEFAULT","PCM"),"encoded audio before ARC return")
        phase="restoring ARC"
    if phase in ("leaving ARC","restoring ARC"):
        state.setdefault("waiting",now)
        require(now-state["waiting"]<16000000,"incomplete output transition")
    else:
        if "waiting" in state:
            require(now-state.pop("waiting")<16000000,"late output transition")
    return [phase,front,output,digital,arc,mute,codec,port,started]

def resident_start(r):
    global resident_since
    resident_since=r["driver"]["window"]
    r["resident"]=dict(same_instance=True,health=[],routes=[],driver_log_checks=0)
    return dict(identity=os.stat(MODULE).st_ino,keys=None,menu_at=0,front_at=0,
                selected=None,phase=None)

def observe_without_driver(r,window):
    """Use identical route, menu, health and log polling in the profile control."""
    global resident_since
    resident_since=window
    require(audio_absent(),"driver present in control")
    r["resident"]=dict(control=True,routes=[],driver_log_checks=0)
    return dict(identity=None,keys=None,menu_at=0,front_at=0,selected=None,phase=None)

def resident_gap(st,phase,now):
    """Keep absence of HDMI packets visible even when ADEC1 says Start=1."""
    if phase[0]=="idle" and phase[-1]=="1" and phase[6]=="NO_AUDIO":
        st.setdefault("gap_since",now)
        if now-st["gap_since"]>=3000000:
            phase[0]="no HDMI audio with running decoder"
    else:
        st.pop("gap_since",None)
    # A closed track can leave several decoder restart attempts separated
    # by 300 ms. Resolve individual starts, retaining the hard checks in
    # check_active for an unexplained burst or changed registration.
    if phase[0]=="idle" and phase[-1]=="0" and st.get("previous_start")=="1":
        st["watch_close"]=now+6000000
    st["previous_start"]=phase[-1]
    return phase

def resident_poll(st,now):
    return .12 if now<st.get("watch_close",0) else .78

def selected_port():
    name=foreground()
    match=re.fullmatch(r"com\.webos\.app\.hdmi([1-4])",name)
    return match[1] if match else ("other" if name else "")

def resident_sample(r,st,row,counters):
    now=CLOCK()
    data=r["resident"]
    if st["identity"] is None:
        require(counters is None and data.get("control") and audio_absent(),"control changed")
    elif os.stat(MODULE).st_ino!=st["identity"]:
        data["same_instance"]=False
        raise ValueError("driver instance changed")
    key=(row[1],row[3],row[4],row[8],row[9])
    changed=key!=st["keys"]
    # Always re-query on signal or mute changes. Checking the actual setting
    # makes the optical path independent of the initiator or player state.
    if changed or now-st["menu_at"]>=1800000 or "waiting" in st:
        sound=sound_items()
        st["menu"]=[sound.get(k) for k in ("soundOutput","soundOutputDigital","eArcSupport")]
        st["menu_at"]=now
        # The audio row is read before the separate webOS service reply.
        # A new Optical choice can race the preceding unmuted ARC sample.
        # Confirm on fresh reads before accepting or rejecting the transition.
        if st["menu"][0]=="external_optical" and row[8:10]==["On","0"]:
            time.sleep(.16)
            sound=sound_items()
            st["menu"]=[sound.get(k) for k in ("soundOutput","soundOutputDigital","eArcSupport")]
            row=read_state()
            data.setdefault("rereads",[]).append(row)
            now=CLOCK()
            key=(row[1],row[3],row[4],row[8],row[9])
    if changed or now-st["front_at"]>=2000000:
        st["selected"]=selected_port()
        st["front_at"]=now
    st["keys"]=key
    phase=resident_gap(st,resident_classify(st,row,st["menu"],st["selected"],now),now)
    if phase!=st["phase"]:
        st["phase"]=phase
        point=[row[0]]+phase
        data["routes"].append(point)
        notify("route",point)
    if st["identity"] is None:return
    # Keep the complete set even if the end-of-run PCM check fails. Do not
    # add new driver commands. Only read two more exported scalar statistics.
    detail=dict(counters,hd_name_seen=statnum("hd_name_seen"),hooks_registered=statnum("hooks_registered"))
    if detail!=st.get("previous_detail"):
        records=data.setdefault("changes",[])
        records.append([CLOCK(),detail])
        if len(records)>2400:del records[:300]
        st["previous_detail"]=detail
    data["last_read"]=CLOCK()
    curr=[counters[k] for k in ("input_starts","hd_status_accepts","calls_matched")]
    if "last_counters" in st:
        require(all(v>=p for v,p in zip(curr,st["last_counters"])),"driver counter decreased")
    st["last_counters"]=curr
    data["health"].append([row[0]]+curr)
    if len(data["health"])>2400:del data["health"][:300]
    if len(data["routes"])>512:del data["routes"][:64]

def resident_faults(buffer):
    """Only counts are exported. Limit the check to this module window."""
    for x in buffer.splitlines():
        if not ("earc_route:" in x or "Oops:" in x or "Kernel panic" in x or "BUG:" in x or
                "Unable to handle kernel" in x or "blocked for more than" in x):continue
        t=re.match(r"^\[\s*(\d+)\.(\d{6})\]",x)
        if not t or int(t[1])*1000000+int(t[2])<resident_since:continue
        if "earc_route:" not in x or re.search(r"unloaded|ERROR|FAILED|refused|WARNING|unexpected",x,re.I):
            return True
    return False
