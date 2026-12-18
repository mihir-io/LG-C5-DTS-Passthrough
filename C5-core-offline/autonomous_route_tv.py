"""C5-local reconnection decisions. The optional test hold never selects the action."""
WEBOS_HOME="com.webos.app.home"
HDMI_THREE="com.webos.app.hdmi3"

def observe_detour(gap,port,menu,power,at):
    mode=gap["mode"]
    if gap.get("cancelled"):return
    if mode=="active":
        if port=="other":
            actual=foreground()
            if not actual:return
            if actual==WEBOS_HOME:
                if not power[0] and at-gap["lost"]<9000000:gap["automatic_home"]=True
                return
            gap["cancelled"]="another app"
        elif port!="3":gap["cancelled"]="another input"
    elif port!="3":
        gap["cancelled"]="left source"
    elif (not power[1] and menu[0]=="tv_speaker" and not gap.get("automatic_speaker") and
          0<=at-gap["lost"]<9000000):
        if sound_items()==dict(REF["menu"],soundOutput="tv_speaker",prevSoundOutput="external_arc"):
            gap["automatic_speaker"]=True

def resume_choice(gap,front,menu,ports):
    if gap.get("cancelled") or not gap.get("released") or gap.get("issued"):return None
    if gap["mode"]=="active":
        if (gap.get("automatic_home") and front==WEBOS_HOME and menu==REF["menu"]
                and ports[2][:3]==["1","1","0"] and ports[3][0]=="On"):return "input"
    elif (gap.get("automatic_speaker") and front==HDMI_THREE and
          menu==dict(REF["menu"],soundOutput="tv_speaker",prevSoundOutput="external_arc") and
          ports[2][:3]==["0","0","1"] and ports[3][0]=="Off"):
        return "receiver"
    return None

def sync_route(st,data,gap,port,menu,power,at):
    observe_detour(gap,port,menu,power,at)
    if gap.get("cancelled") and not gap.get("reported"):
        sleep_note(st,data,"leave selection alone",gap["cancelled"])
        gap["reported"]=True
    if power!=(1,1):
        gap.pop("up",None)
        return
    now=CLOCK()
    if now-gap.setdefault("up",now)<1400000:return
    if TEST_HOLD and not gap.get("acknowledged"):return
    if not gap.get("released"):
        gap["released"]=now
        sleep_note(st,data,"resume permitted",gap["mode"])
    if now-gap["released"]>32000000 and not gap.get("issued"):
        gap["cancelled"]="expired"
    if gap.get("cancelled") and port!="3":return
    if port=="3" and menu==JOIN_CANARY:
        if read_state()[8:10]!=["On","0"]:return
        if gap.get("issued")=="receiver" and not gap.get("history_done"):
            try:connected=receiver()
            except (ValueError,KeyError,subprocess.SubprocessError):return
            if connected!=GATED["connected"]:return
            x=sound_items()
            if (x.get("prevSoundOutput") in ("tv_speaker","external_arc") and
                dict(x,prevSoundOutput=REF["menu"]["prevSoundOutput"])==REF["menu"]):
                require(foreground()==HDMI_THREE and cable_levels()==(1,1) and
                        REF["menu"]["prevSoundOutput"]=="tv_external_speaker","history state")
                gap["history_done"]=True
                require(write_menu("prevSoundOutput","tv_external_speaker"),"history restore")
                sleep_note(st,data,"menu history",True)
            elif x!=REF["menu"]:return
        gap.setdefault("confirmed",CLOCK())
        return
    if gap.get("issued") or gap.get("cancelled"):return
    x=sound_items()
    front=foreground()
    choice=resume_choice(gap,front,x,output_ports())
    if not choice:return
    require(CLOCK()-now<1900000 and os.stat(MODULE).st_ino==st["identity"] and
            statnum("hd_status_accepts")==gap["count"],"decision expired")
    if cable_levels()!=(1,1) or foreground()!=front or sound_items()!=x:return
    if choice!=resume_choice(gap,front,x,output_ports()):return
    # Consume the edge before acting. A lost reply must not cause a second switch.
    gap["issued"]=choice
    sleep_note(st,data,"automatic return",[choice,front,x["soundOutput"]])
    if choice=="input":
        require(lg_app("launch",3)["ok"],"HDMI 3 launch declined")
    else:
        require(write_menu("soundOutput","external_arc"),"ARC route declined")

def finish_early_stream(st,data,gap):
    # An independent source can resume before the second EDID read. Only accept
    # one fresh admission after the physical return on a fully validated route.
    require(gap.get("released") and not gap.get("cancelled") and cable_levels()==(1,1) and
        statnum("hd_status_accepts")==gap["count"]+1,"unconfirmed early output")
    start,x=check_join_snapshot(st,True)
    for i in range(5):
        row=active_row(read_state())
        h=values("hdmi")
        if (row[1:3] in (["DTS","48000"],["DTS_HD","192000"]) and row[3:5]==["HDMI_PORT1","1"]
            and row[7:10]==["0","On","0"] and h.get("AudioData")=="1" and h.get("HDMIConnected")=="1"
            and int(h["N"])>0 and int(h["CTS"])>0 and output_ports()[2][:4]==["1","1","0","Pass-Through"]):
            break
        time.sleep(.08)
    else:raise ValueError("missing early output evidence")
    require(CLOCK()-start<2900000 and statnum("hd_status_accepts")==gap["count"]+1 and
            cable_levels()==(1,1) and foreground()==HDMI_THREE and edid_digest(3)==FED_TRIAL and
            sound_items()==REF["menu"] and receiver()==GATED["connected"],"early output moved")
    if x["templates"]==NATIVE:sleep_note(st,data,"LG regenerated DTS",x["ports"])
    st.update(menu=JOIN_CANARY,menu_at=CLOCK(),selected="3",trial_seen=CLOCK(),keys=None,refresh=True)
    sleep_note(st,data,"source already active",[row[1],row[2]])
    sleep_note(st,data,"rejoined",[gap["mode"],st["identity"],bool(gap.get("sent")),gap["count"]])
    sampler.detached=False
    del st["physical"]
    return True
