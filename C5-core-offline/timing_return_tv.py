"""An early status is only a candidate. There is no output or menu write here."""

def valid_hdmi_clock(h):
    key=(h.get("Codec"),h.get("SamplingRate"))
    if (h.get("HDMIConnected")!="1" or h.get("AudioData")!="1"
        or key not in (("DTS","48000"),("DTS_HD","192000"))
        or not all(str(h.get(k,"")).isdigit() and int(h[k])>0 for k in ("N","CTS"))):
        return None
    return list(key)

def arc_path(out):
    optical,arc,earc=out[1:]
    return (optical[:4]==["0","0","0","1"] and arc[:3]==["1","1","0"]
            and arc[3] in ("PCM","Pass-Through") and earc[0] in ("Off","On"))

def arm_earc_readback(st,gap,current,power,row,at):
    # Called only after live menu, input selection and sink pulse checks.
    if (gap["mode"]!="earc" or current!=NORMAL or power!=(1,1) or row[8:10]!=["Off","0"]
        or not gap.get("earc_off") or gap.get("reduced") not in OPTION_EDID["earc"]
        or not gap.get("return_at") or gap.get("sent") or st.get("physical")
        or ("pulse" in gap and "restored_pin" not in gap)
        or not 1400000<CLOCK()-gap["return_at"]<7900000 or edid_digest(3)!=FED_TRIAL):
        return
    ports=output_ports()
    if not arc_path(ports) or ports[3][0]!="Off":return
    if luna_audio("getARCState").get("arcActivation")!="eARC":return
    with sampler.lock:
        if not sampler.baseline or sampler.baseline[3]!=gap["count"]:return
        w=sampler.windows[-1]
        if w.get("candidate") or CLOCK()-at>700000 or statnum("hd_status_accepts")!=gap["count"]:return
        w["arm"]=[at,CLOCK(),gap["return_at"],gap["count"],st["identity"]]
        gap["timing_window"]=w

def admit_candidate(w,v,base,now):
    # Runs under the counter lock. Never wait for IPC or sleep on this thread.
    if v[3]==base[3]:return "candidate" not in w
    if not w.get("arm") or v[3]!=base[3]+1:return False
    a,armed,back,count,identity=w["arm"]
    first=w.get("candidate",now)
    if (count!=base[3] or not 0<=armed-a<=700000 or not 0<=first-armed<=1100000
        or not 0<=first-a<=1500000 or not 1400000<first-back<8300000
        or not 0<=now-first<800000 or os.stat(MODULE).st_ino!=identity
        or cable_levels()!=(1,1) or edid_digest(3)!=FED_TRIAL):
        return False
    h=values("hdmi")
    key=valid_hdmi_clock(h)
    ports=output_ports()
    if (not key or key!=w.get("clocked",key) or not arc_path(ports)
        or (w.get("hardware_on") and ports[3][0]!="On")):return False
    if "candidate" not in w:
        w.update(candidate=first,clocked=key,initial_ports=ports,clock_pair=[h["N"],h["CTS"]])
    if ports[3][0]=="On":w.setdefault("hardware_on",ports[0])
    return True

def confirm_earc(st,data,gap):
    # The kernel can announce the new status before sndout reflects On.
    # Never mark the return complete or authorize a refresh on that status.
    w=gap.get("timing_window",{})
    at=CLOCK()
    with sampler.lock:
        if sampler.problem:raise ValueError(sampler.problem)
        if sampler.baseline is not None:
            sampler.sample()
        first=w.get("candidate")
        if first and not w.get("hardware_on"):
            require(0<=CLOCK()-first<800000 and sampler.baseline is not None,"eARC status expired")
            return False
    require(gap["mode"]=="earc" and not gap.get("sent") and gap.get("earc_off") and
            gap.get("return_at") and gap.get("reduced") in OPTION_EDID["earc"] and
            not st.get("physical") and ("pulse" not in gap or gap.get("restored_pin")) and
            (first or gap.get("confirmed") or w.get("arm")),"unobserved eARC return")
    if first:
        require(0<=w["hardware_on"]-first<800000 and at-first<1300000,"eARC activation too late")
    ports=output_ports()
    live=valid_hdmi_clock(values("hdmi"))
    require(arc_path(ports) and ports[3][0]=="On" and live and w.get("clocked",live)==live
            and luna_audio("getARCState").get("arcActivation")=="eARC"
            and read_option()==NORMAL and foreground()==HDMI_THREE and cable_levels()==(1,1)
            and read_state()[8:10]==["On","0"] and edid_digest(3)==FED_TRIAL and
            statnum("hd_status_accepts")==gap["count"]+1,"eARC return evidence")
    gap.setdefault("confirmed",ports[0])
    gap["return_codec"]=live
    sleep_note(st,data,"eARC status verified",[first,w.get("hardware_on"),ports[0],live])
    return True

def confirm_earc_stream(gap,row,h):
    ports=output_ports()
    require(row[1:3]==valid_hdmi_clock(h)==gap["return_codec"] and arc_path(ports)
            and ports[2][3]=="Pass-Through" and ports[3][0]=="On"
            and statnum("hd_status_accepts")==gap["count"]+1,"stream changed during eARC return")
    rate=row[2]
    logs=audio_events()
    def stamp(line):
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
        return int(m[1])*1000000+int(m[2]) if m else 0
    outputs=[l for l in logs if "eARC Output Format :" in l and stamp(l)>gap["return_at"]]
    require(outputs and outputs[-1].endswith("eARC Output Format : 1, "+rate),
            "missing eARC status callback")
    when=stamp(outputs[-1])
    channels="2" if rate=="48000" else "8"
    require(any(0<=stamp(l)-when<12000 and "ARC ??? "+channels+" ch" in l and rate+" Hz" in l
                for l in logs),"unmatched eARC channel callback")
    gap.get("timing_window",{})["checked_output"]=[when,CLOCK(),row[1],row[2]]
