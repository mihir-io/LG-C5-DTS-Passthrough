"""C5 temporary display excursions. Do not treat LG's own HPD pulses as physical disconnects."""
def display_choice():
    dim={"gameInput":"hdmi3"}
    x=sound_call("getSystemSettings",dict(category="other",dimension=dim,keys=["gameOptimization","uhdDeepColor"]))
    require(x.get("returnValue") and x.get("dimension")==dim,"HDMI selector")
    v=x["settings"]
    return (v["gameOptimization"],v["uhdDeepColor"])

def display_idle(st,data,row,counters):
    now=CLOCK()
    d=st.get("display")
    if d is None:
        if (st.get("selected")!="3" or st.get("menu")!=JOIN_CANARY or
              any(k in st for k in ("physical","option","recover","opt_at")) or
              now-st.get("trial_seen",-5000000)>3800000):
            return False
        if edid_digest(3)==FED_TRIAL and cable_levels()==(1,1):return False
        kind={("off","4k"):"game",("on","off"):"deep"}.get(display_choice())
        if kind is None:return False
        require(foreground()==HDMI_THREE and read_option()==NORMAL and cable_levels()[1],"display start")
        d=st["display"]=dict(mode=kind,started=now,count=st["previous_detail"]["hd_status_accepts"])
        st.pop("trial_seen",None)
        sleep_note(st,data,"display change",[kind,st["identity"],d["count"]])
    require(now-d["started"]<31000000 and row[8:10]==["On","0"] and cable_levels()[1],
            "display timeout or sink loss")
    if "query" in st:
        worker,result=st["query"]
        if worker.is_alive():
            require(now-st["issued"]<4000000,"display menu timeout")
            return True
        worker.join()
        del st["query"]
    count=counters["hd_status_accepts"]
    if count==d["count"] and now-d.get("read_at",0)<275000:return True
    d["read_at"]=now
    current=display_choice()
    pins=cable_levels()
    block=edid_digest(3)
    mode=d["mode"]
    away,alt,alt_dts=DISPLAY_PROFILES[mode]
    require(current in (away,DISPLAY_NORMAL) and read_option()==NORMAL and
            foreground()==HDMI_THREE and pins[1],"unexpected display route")
    view=[current,pins,block]
    if view!=d.get("view"):
        d["view"]=view
        sleep_note(st,data,"display observed",view)
    if count!=d["count"]:
        require(not d.get("accepted") and current==away and block==alt_dts and
                d.get("alternate")==alt_dts and pins==(1,1) and count==d["count"]+1 and
                statnum("hd_status_accepts")==count and receiver()==GATED["connected"] and
                output_ports()[2][:3]==["1","1","0"] and row[1] in ("DTS","DTS_HD") and
                min(int(values("hdmi")[k]) for k in ("N","CTS"))>0,"unverified display stream")
        d.update(count=count,accepted=now)
        sleep_note(st,data,"alternate stream",[mode,block,count])
    if current==away:
        require("confirmed" not in d,"new display change during return")
        if block in (alt,alt_dts):d["alternate"]=block
        return True
    if pins!=(1,1) or block not in (FED_TRIAL,FED_ORIG):
        d.pop("stable",None)
        return True
    require(d.get("alternate") in (alt,alt_dts),"unrecognized alternate capabilities")
    d.setdefault("confirmed",CLOCK())
    if not rejoin_when_ready(st,data,d,row,"3",JOIN_CANARY,pins):return True
    st.update(power=pins,trial_seen=CLOCK())
    del st["display"]
    return True
