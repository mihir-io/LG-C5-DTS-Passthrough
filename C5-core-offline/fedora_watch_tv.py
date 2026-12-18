"""Validate the decoder actually used on HDMI 3. Permit only a bounded Optical detour."""
def active_row(row):
    a=values("adec.p0")
    if a.get("Start")=="1":
        require(a.get("Connect")=="HDMI_PORT1" and a.get("Open")=="1","unverified second input")
        row[3:8]=[a[k] for k in ("Connect","Start","CurCodec","SrcChannel","Mute")]
    return row

def unclocked_core(st,row,menu,front,now):
    # After a hot plug the last HDMI codec name can survive the loss of
    # both clock fields. Keep the raw row. Never count it as an audio lock.
    if not (st.get("verified_opt") and front=="3" and 0<=now-st["opt_at"]<16000000
            and row[1:3]==["DTS","0"] and row[8]=="Off"
            and menu[0] in ("external_optical","external_arc")
            and (menu[0]!="external_optical" or row[9]=="1")):return False
    for _ in range(2):
        h=values("hdmi")
        if any(h.get(k)!="0" for k in ("N","CTS","SamplingRate")):return False
        if h.get("Codec") not in ("DTS","NO_AUDIO") or h.get("HDMIConnected")!="1":return False
    return (statnum("hd_status_accepts")==st["opt_count"] and edid_digest(3) in (FED_ORIG,
            "0012be7a31ff7b1c5043535c287808c14414e1495b950f03fef47bcd934fea3e"))

def trip_route(st,data,row,changed):
    # On the normal path keep settings latency off the counter checks.
    # A physical output change has priority over any older asynchronous reply.
    now=CLOCK()
    if row[8:10]==["On","0"] and "opt_at" not in st:
        menu_sample(st,data,row,changed)
        return row
    if "opt_at" not in st:
        require(row[9]=="1","unexpected eARC loss")
        st["opt_at"]=now
        st["opt_count"]=statnum("hd_status_accepts")
    require(now-st["opt_at"]<16000000,"optical did not restore")
    if "query" in st:
        w,result=st["query"]
        if not w.is_alive():
            w.join()
            del st["query"]
    if changed or "opt_read" not in st or now-st["opt_read"]>=440000:
        at,menu,port=menu_result()
        require(menu[0] in ("external_arc","external_optical") and port=="3" and menu[2]=="on",
                "unexpected optical setting")
        row=active_row(read_state())
        st.update(menu=menu,menu_at=at,selected=port,opt_read=CLOCK())
        data.setdefault("detour",[]).append([at,menu[0],row[8],row[9],row[1]])
    if st["menu"][0]=="external_optical":
        require(row[9]=="1" and now-st["opt_at"]<8500000,"optical output guard")
        st["verified_opt"]=True
    else:
        require(st.get("verified_opt"),"unexpected ARC mute")
        if row[8:10]==["On","0"]:
            require("query" not in st,"menu still pending")
            for k in ("opt_at","verified_opt","opt_read","opt_count"):st.pop(k)
            st["refresh"]=True
    return row
