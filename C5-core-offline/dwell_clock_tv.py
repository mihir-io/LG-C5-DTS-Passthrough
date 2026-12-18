"""Suspend transition timers only during a verified, quiescent non-eARC route."""
def dwell_proof(mode,block,power,row,ports,h):
    if not (mode in ("speaker","buds","optical") and block==OPT_DIGEST and power==(1,1)
            and row[8:10]==["Off","1"] and ports[2][:3]==["0","0","1"] and ports[3]==["Off","1","0"]
            and h.get("HDMIConnected")=="1" and h.get("Codec") in ("DTS","NO_AUDIO","PCM")
            and all(h.get(k)=="0" for k in ("SamplingRate","N","CTS"))):
        return False
    if mode=="optical":return output_evidence(ports,"external_optical")
    return ports[1][:4]==["0","0","0","1"]

def dwell_clock(st,data,gap,current,block,power,row):
    mode=gap["mode"]
    if mode not in ("speaker","buds","optical"):return
    if current==NORMAL:
        if "dwell_last" in gap and "end_dwell" not in gap:
            gap["end_dwell"]=CLOCK()
            sleep_note(st,data,"hold ended",[mode,gap["elapsed"],gap["ticks"]])
        return
    require("end_dwell" not in gap,"repeat detour")
    now=CLOCK()
    ok=dwell_proof(mode,block,power,row,output_ports(),values("hdmi"))
    if not ok:
        # A menu sample can span the return. No time credit without fresh proof.
        if "dwell_last" in gap:
            require(now-gap["dwell_last"]<1800000,"lost idle route")
        return
    with sampler.lock:
        if sampler.baseline is None:return
        w=sampler.windows[-1]
        require(statnum("hd_status_accepts")==gap["count"]==sampler.baseline[3],"admission away")
        if "dwell_last" not in gap:
            require(now-gap["start_at"]<8100000,"late idle")
            gap.update(dwell_last=now,ticks=0,elapsed=0)
            w["idle_begin"]=now
        diff=now-gap["dwell_last"]
        require(0<=diff<2200000 and now-w["idle_begin"]<196000000,"idle proof expired")
        gap.update(elapsed=gap["elapsed"]+diff,dwell_last=now,ticks=gap["ticks"]+1)
        w.update(held=gap["elapsed"],proofs=gap["ticks"],max_gap=max(w.get("max_gap",0),diff))
    if gap["ticks"]==1 or gap["ticks"]%60==0:sleep_note(st,data,"verified idle",[mode,gap["elapsed"],gap["count"]])
