"""HDMI 1 only. Count isolated unaccepted 768000 detections separately during Optical."""
def retry_evidence(w,now,v,baseline):
    # Never allow extra routing, mute changes or accepted DTS status. A new
    # input start is a distinct retry only on a known, confirmed PCM route.
    extra=w.setdefault("retry_evidence",[])
    n=v[0]-baseline[0]-3
    if n<=0 and not extra:return 0
    require(v[1:]==baseline[1:] and len(extra)<=n<=min(len(extra)+1,9),"not an isolated retry")
    if n==len(extra):return n
    require(now-w["start"]<14000000 and now-w["changes"][-2][0]>=230000,"retry interval")
    before=output_ports()
    h=values("hdmi")
    row=read_state()
    mode="external_optical" if row[9]=="1" else "external_arc"
    want=OPT_DIGEST if mode=="external_optical" else STOCK_LINK
    require(row[3]=="HDMI_PORT3" and row[8]=="Off" and row[10:12]==["1","0"]
        and h["Codec"] in ("DTS","NO_AUDIO") and h["SamplingRate"]=="768000" and h["HDMIConnected"]=="1"
        and h["N"]=="23296" and h["CTS"] in ("70312","70313","140625")
        and output_evidence(before,mode) and edid_digest(1)==want,"unidentified input retry")
    require(0<w["start"]-w["prior"]<1500000,"missing previous ARC observation")
    # Sample the same physical state twice, close together. Fetch the
    # timestamped callback history afterwards. Reading it can span a menu
    # transition, so a subsequent ARC callback must not timestamp Optical.
    after=output_ports()
    require(output_evidence(after,mode) and 0<=after[0]-now<170000,"split physical retry")
    history=[]
    for line in audio_events():
        t=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
        if t and int(t[1])*1000000+int(t[2])<=after[0]:history.append(line)
    mark=pcm_event(history,w["prior"],mode)
    require(mark and mark<=before[0] and statnum("hd_status_accepts")==baseline[3],
            "retry without confirmed PCM")
    extra.append([now,mode,mark,h["N"],h["CTS"],row,after,v])
    return n
