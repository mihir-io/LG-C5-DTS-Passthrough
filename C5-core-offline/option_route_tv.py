"""Pause only on a recognized HDMI 3 menu transition. The supervisor never changes that preference."""
NORMAL=("external_arc","passThrough","on","bitstream")
KNOWN={("external_arc","passThrough","on","pcm"):"inpcm",
       ("external_arc","pcm","on","bitstream"):"outpcm",
       ("external_arc","passThrough","off","bitstream"):"earc",
       ("tv_speaker","passThrough","on","bitstream"):"speaker"}
def read_option():
    keys=["soundOutput","soundOutputDigital","eArcSupport","inputAudioFormatHDMI3"]
    a=sound_call("getSystemSettings",{"category":"sound","keys":keys})
    require(a.get("returnValue") is True,"HDMI 3 menu read")
    return tuple(a["settings"][k] for k in keys)

def options_idle(st,data,row,counters):
    gap=st.get("option")
    now=CLOCK()
    if not gap:
        if (st.get("selected")!="3" or st.get("menu")!=JOIN_CANARY or "physical" in st or
                "recover" in st or "opt_at" in st or now-st.get("trial_seen",-5000000)>3800000):
            return False
        # No extra settings calls during normal playback unless pending or the link changes.
        if (not st.pop("option_pending",False) and row[8:10]==["On","0"] and
                edid_digest(3)==FED_TRIAL and cable_levels()==(1,1)):
            return False
        current=read_option()
        kind=KNOWN.get(current)
        if not kind or foreground()!=HDMI_THREE or not cable_levels()[1]:
            return False
        gap=st["option"]=dict(mode=kind,start_at=now,count=st["previous_detail"]["hd_status_accepts"])
        st.pop("trial_seen",None)
        sleep_note(st,data,"option suspended",[kind,current,gap["count"]])
    require(now-gap["start_at"]<25000000,"setting did not settle")
    require(counters["hd_status_accepts"]==gap["count"]==statnum("hd_status_accepts"),
            "new encoded acceptance while setting suspended")
    if "query" in st:
        worker,result=st["query"]
        if worker.is_alive():
            require(now-st["issued"]<4000000,"pending setting query")
            return True
        worker.join()
        del st["query"]
    if now-gap.get("read_at",0)<360000:return True
    gap["read_at"]=now
    current=read_option()
    power=cable_levels()
    require(foreground()==HDMI_THREE and power[1] and (current==NORMAL or KNOWN.get(current)==gap["mode"]),
            "unrelated input, menu or receiver change")
    block=edid_digest(3)
    view=[current,block,row[8:10],power]
    if gap.get("view")!=view:
        gap["view"]=view
        sleep_note(st,data,"option observed",view)
    if current!=NORMAL:
        if block in OPTION_EDID[gap["mode"]]:gap["reduced"]=block
        require("confirmed" not in gap,"repeated menu change")
        return True
    if power!=(1,1) or row[8:10]!=["On","0"] or output_ports()[3][0]!="On":
        gap.pop("stable",None)
        return True
    if not gap.get("reduced"):
        if block==FED_TRIAL and not gap.get("sent"):
            # No reduced record was seen, so we cannot authorize a write.
            if sound_items()!=REF["menu"]:return True
        else:return True
    gap.setdefault("confirmed",CLOCK())
    if not rejoin_when_ready(st,data,gap,row,"3",list(current[:3]),power):return True
    st["power"]=power
    st.pop("option_pending",None)
    del st["option"]
    return True
