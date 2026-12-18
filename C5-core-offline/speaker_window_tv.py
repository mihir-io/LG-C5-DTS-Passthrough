"""Additional bound for the two observed HDMI routing phases of a speaker round trip."""
def mark_speaker_phase(gap, current, block, row, power):
    if gap["mode"]!="speaker" or gap.get("split"):return
    if current!=NORMAL:
        if (block in OPTION_EDID["speaker"] and row[8:10]==["Off","1"]
            and output_ports()[2][:3]==["0","0","1"]):
            gap["on_speaker"]=True
        return
    if not (gap.get("on_speaker") and block==FED_ORIG and row[8:10]==["Off","0"] and
            power==(1,1) and output_ports()[2][:4]==["1","1","0","PCM"]):
        return
    with sampler.lock:
        if sampler.baseline is None:return
        w=sampler.windows[-1]
        if "speaker_return" in w:return
        c=sampler.sample()
        require(c["hd_status_accepts"]==gap["count"]==sampler.baseline[3],"speaker acceptance")
        w["speaker_return"]=[CLOCK(),c["calls_matched"]]
        gap["split"]=True

def speaker_budget(w,initial,v,now):
    # All other routes keep the existing total. This exception is for two
    # separately observed phases only, with no new encoded acceptance.
    if 0<=v[1]-initial[1]<=12:return True
    if "speaker_return" not in w:return False
    at,boundary=w["speaker_return"]
    if not (0<at-w["start"]<11000000 and 0<=now-at<6800000 and
            0<=boundary-initial[1]<=8 and 0<=v[1]-boundary<=8
            and v[0]-initial[0]<=2 and v[3]==initial[3]):return False
    # A stale DTS label after this EDID change has neither clock. An
    # actual clocked source must never use the exception.
    h=values("hdmi")
    return (h.get("HDMIConnected")=="1" and h.get("Codec") in ("DTS","NO_AUDIO") and
            all(h.get(k)=="0" for k in ("N","CTS","SamplingRate")) and
            edid_digest(3)==FED_ORIG and output_ports()[2][:3]==["1","1","0"])
