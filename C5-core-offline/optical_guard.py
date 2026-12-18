"""One deliberate, time-limited optical detour during the paired settings test.
It observes the menu and the ARC leg, and never unmutes or sets an output."""
def output_guard(data,s,now,query):
    normal=s[8:10]==["On","0"]
    if "armed" not in data or data.get("done"):
        require(normal,"eARC or output mute changed")
        return True
    if normal:
        if "left" in data:
            require(now-data["left"]<16000000 and query().get("soundOutput")=="external_arc",
                    "ARC recovery not confirmed")
            data["done"]=now
        elif now-data["armed"]>=10000000:
            data["done"]=now
        return True
    m=query()
    output=m.get("soundOutput")
    require(s[3]=="HDMI_PORT3" and s[8] in ("On","Off") and s[9] in ("0","1")
            and output in ("external_optical","external_arc"),"unexpected route")
    if "left" not in data:
        require(now-data["armed"]<10000000 and output=="external_optical" and s[9]=="1",
                "unexpected output change")
        data["left"]=now
    require(now-data["left"]<16000000,"ARC return deadline")
    if output=="external_optical":
        require(now-data["left"]<8000000 and "returning" not in data and s[9]=="1",
                "optical time, menu or mute changed")
    else:
        data.setdefault("returning",now)
    if s[8]=="Off":
        require(s[1] in ("NO_AUDIO","UNKNOWN","DEFAULT","PCM"),"encoded stream with ARC off")
    data.setdefault("observations",[]).append([now,output,s[8],s[9],s[1]])
    return False

def confirm_paused_source(state,s,now):
    # A stopped decoder with a healthy, selected HDMI source is idle. This
    # can only run on a fresh host observation of three paused samples.
    if "gap" not in state or now-state["gap"]>=20000000:return False
    if s[3:5]!=["HDMI_PORT3","0"] or s[1] not in ("NO_AUDIO","DEFAULT","UNKNOWN"):return False
    if s[8:10]!=["On","0"] or foreground()!="com.webos.app.hdmi1":return False
    m=sound_items()
    if m.get("soundOutput")!="external_arc" or m.get("soundOutputDigital")!="passThrough":return False
    if m.get("eArcSupport")!="on" or edid_digest(1)!=DTS_LINK:return False
    state["transitions"].append([now,"paused",s[3],s[1],now-state.pop("gap")])
    state["compressed"]=False
    return True
