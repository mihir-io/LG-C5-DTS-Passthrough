"""Physical loss of the single eARC sink. No menu or EDID writes in this state."""
def bridge_power():
    p=raw("/proc/lgtv-driver/hdmi_status/hdmi.p2").splitlines()
    levels=[k for k in (0,1) if b"link_hdmi_5v:%d"%k in p]
    require(len(levels)==1,"ambiguous physical signal")
    return levels[0]

def bridge_wait(st,data,row,counters):
    power=bridge_power()
    now=CLOCK()
    if "sink" not in st:
        if power:
            st["powered"]=now
            return False
        require("powered" in st and now-st["powered"]<2000000 and st.get("selected")=="3" and
                st["menu"]==["external_arc","passThrough","on"] and not st.get("recover") and
                st.get("trial_seen") and now-st["trial_seen"]<3000000 and
                st["previous_detail"]["hd_status_accepts"]>0 and not st.get("sink_done"),"unarmed sink loss")
        st["sink"]={"start":now,"accepted":st["previous_detail"]["hd_status_accepts"]}
        st.pop("trial_seen",None)
        renew_note(data,"sink lost",[power,row[8:10],st["sink"]["accepted"]])
    gap=st["sink"]
    require(now-gap["start"]<385000000 and counters["hd_status_accepts"]==gap["accepted"] and
            statnum("hd_status_accepts")==gap["accepted"],"sink wait expired or new acceptance")
    # Discard an outstanding pre-loss reply. It cannot establish a valid route after reconnection.
    if "query" in st:
        th,result=st["query"]
        if th.is_alive():
            require(now-st["issued"]<4500000,"prior menu query stalled")
            return True
        th.join()
        del st["query"]
    if not power or row[8:10]!=["On","0"]:
        gap.pop("back",None)
        return True
    gap.setdefault("back",now)
    if now-gap["back"]<1350000 or now-gap.get("last",0)<1100000:return True
    gap["last"]=now
    at,menu,port=menu_result()
    if menu!=["external_arc","passThrough","on"] or port!="3":return True
    try:cap=receiver()
    except (ValueError,KeyError,subprocess.SubprocessError):return True
    require(cap==GATED["connected"],"different receiver")
    if not (bridge_power() and read_state()[8:10]==["On","0"] and
            output_ports()[2][:3]==["1","1","0"]):return True
    require(statnum("hd_status_accepts")==gap["accepted"] and CLOCK()-at<2200000,"invalid receiver return")
    st.update(selected=port,menu=menu,menu_at=at,sink_done=True,refresh=True)
    renew_note(data,"sink back",[power,read_state()[8:10],gap["accepted"],edid_digest(3)])
    del st["sink"]
    return False
