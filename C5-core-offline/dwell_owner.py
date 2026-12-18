"""Credit a verified idle interval independently from the two bounded handovers."""
from fast_owner import fast,once,source,owner,sys,check
from option_resident import PROFILES

def extended():
    original,ref=fast()
    b=original.decode("ascii")
    p=dict(PROFILES,buds=PROFILES["speaker"])
    b=once(b,"OPTION_EDID="+repr(p),"OPTION_EDID="+repr(dict(p,optical=PROFILES["speaker"])))
    b=once(b,'("bt_soundbar","passThrough","on","bitstream"):"buds"}',
           '("bt_soundbar","passThrough","on","bitstream"):"buds",\n       ("external_optical","passThrough","on","bitstream"):"optical"}')
    b=once(b,'["bt_soundbar","passThrough","on"]) and',
           '["bt_soundbar","passThrough","on"],["external_optical","passThrough","on"]) and')
    b=once(b,'def options_idle(',source("dwell_clock_tv.py")+'\ndef options_idle(')
    b=once(b,'    mark_speaker_phase(gap,current,block,row,power)',
           '''    dwell_clock(st,data,gap,current,block,power,row)
    mark_speaker_phase(gap,current,block,row,power)''')
    b=once(b,'now-gap["start_at"]<25000000','now-gap["start_at"]-gap.get("elapsed",0)<25000000')
    b=once(b,'or now-w["start"]<16000000','or now-w["start"]-w.get("held",0)<16000000')
    b=once(b,'0<at-w["start"]<11000000','0<at-w["start"]-w.get("held",0)<11000000')
    # Validate Optical with actual PCM and ARC port state. The original
    # Optical routine remains in place for paths outside this experiment.
    b=once(b,'    if current!=NORMAL:\n        if block in OPTION_EDID[gap["mode"]]',
        '''    if current!=NORMAL:
        if gap["mode"]=="optical" and now-gap["start_at"]>1500000:
            ports=output_ports()
            require(output_evidence(ports,"external_optical") or read_option()==NORMAL,
                    "unexpected optical output")
            if "opt_pcm" not in gap and output_evidence(ports,"external_optical"):
                stamp=pcm_event(audio_events(),gap["start_at"]-1500000,"external_optical")
                if stamp:gap["opt_pcm"]=stamp
                elif now-gap["start_at"]>4000000:raise ValueError("no Optical PCM callback")
        if block in OPTION_EDID[gap["mode"]]''')
    b=once(b,'    gap.setdefault("confirmed",CLOCK())\n    if not rejoin_when_ready(st,data,gap,row,"3",list(current[:3]),power)',
           '''    require(gap["mode"]!="optical" or gap.get("opt_pcm"),"unproven Optical PCM")
    gap.setdefault("confirmed",CLOCK())
    if not rejoin_when_ready(st,data,gap,row,"3",list(current[:3]),power)''')
    check(source("core_session.py") in b and all(b.count(k)==original.count(k.encode()) for k in
        ("setConfigs","service_update(","updateEdid","setSystemSettings",'"launch"',"insmod")),"scope")
    compile(b,"<verified idle>","exec")
    return b.encode("ascii"),ref
if __name__=="__main__":owner(*sys.argv[1:],prepare=extended)
