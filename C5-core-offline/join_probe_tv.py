"""Input selection and restoring an automatic speaker fallback belong only to this test."""
LG_HOME="com.webos.app.home"
def lab_record(r,key,detail):
    msg("lab",[CLOCK(),key,detail])
def lab_level(r):
    n=2 if EXPECT=="active" else 1
    if physical()[n][0]=="0" and "lost" not in r:
        r["lost"]=CLOCK()
        r["accepted"]=accept_count()
        lab_record(r,"physical loss",EXPECT)
    if "lost" not in r or "complete" in r:return
    if EXPECT=="orei" and "fallback" not in r and physical()[n][0]=="0":
        if CLOCK()-r.get("fallback_read",0)>600000:
            r["fallback_read"]=CLOCK()
            if sound_items()==dict(REF["menu"],soundOutput="tv_speaker",prevSoundOutput="external_arc"):
                r["fallback"]=True
                lab_record(r,"automatic speaker selection",True)
    if not r.get("confirmed"):return
    if not all(x[0]=="1" for x in physical()):
        r.pop("steady",None)
        return
    now=CLOCK()
    if now-r.setdefault("steady",now)<1100000 or now-r.get("action_read",0)<750000:return
    r["action_read"]=now
    require(r["instance"]==live_id() and accept_count()==r["accepted"],"changed driver or stream")
    front=foreground()
    if EXPECT=="active":
        if front==LG_HOME and not r.get("selected_again"):
            require(physical()[2][0]=="1" and sound_items()==REF["menu"],"HDMI 3 selection state")
            r["selected_again"]=True
            require(lg_app("launch",3)["ok"],"HDMI 3 return")
            lab_record(r,"select HDMI 3",front)
        elif front==LG3:
            r["complete"]=True
            lab_record(r,"HDMI 3 active",True)
        return
    # An explicitly selected speaker or any unrelated menu must never trigger a write.
    if front!=LG3:return
    menu=sound_items()
    if (r.get("fallback") and "restore" not in r and menu==dict(REF["menu"],soundOutput="tv_speaker",
          prevSoundOutput="external_arc") and physical()[1][0]=="1" and
          output_ports()[2][:3]==["0","0","1"] and read_state()[8:10]==["Off","1"]):
        r["restore"]=CLOCK()
        require(write_menu("soundOutput","external_arc"),"ARC restoration")
        lab_record(r,"restore ARC",True)
        return
    if menu.get("soundOutput")!="external_arc" or read_state()[8:10]!=["On","0"]:return
    if soft(receiver)!=PROFILE["connected"]:return
    if menu==REF["menu"]:
        r["complete"]=True
        lab_record(r,"original eARC route",True)
        return
    if ("history" not in r and r.get("fallback") and menu.get("prevSoundOutput") in ("tv_speaker","external_arc")
        and dict(menu,prevSoundOutput=REF["menu"]["prevSoundOutput"])==REF["menu"]):
        r["history"]=CLOCK()
        require(write_menu("prevSoundOutput",REF["menu"]["prevSoundOutput"]),"ARC history")
        lab_record(r,"restore menu history",True)
