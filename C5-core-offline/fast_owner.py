"""Tolerate a single, verified live source at the instant of a confirmed settings return."""
from buds_owner import assemble_buds,check,owner,sys,once,source

EARLY=r'''
def returning_input(st,data,gap,counts):
    # Keep the existing stop for a stream accepted while an output is still away.
    require(gap.get("confirmed") and not st.get("physical") and gap.get("reduced") in OPTION_EDID[gap["mode"]]
            and gap["mode"] in ("speaker","buds","earc","optical") and
            counts["hd_status_accepts"] in (gap["count"],gap["count"]+1) and
            read_option()==NORMAL and cable_levels()==(1,1) and foreground()==HDMI_THREE and
            read_state()[8:10]==["On","0"] and edid_digest(3)==FED_TRIAL and
            statnum("hd_status_accepts")==gap["count"]+1,"unexpected acceptance outside confirmed return")
    return finish_early_stream(st,data,gap)
'''

def fast():
    s,ref=assemble_buds()
    b=s.decode("ascii")
    b=once(b,"def options_idle(",EARLY+"\ndef options_idle(")
    b=once(b,'''    require(counters["hd_status_accepts"]==gap["count"]==statnum("hd_status_accepts"),
            "new encoded acceptance while setting suspended")''',
        '''    if counters["hd_status_accepts"]!=gap["count"] or statnum("hd_status_accepts")!=gap["count"]:
        return returning_input(st,data,gap,counters)''')
    b=once(b,'''require(gap.get("released") and not gap.get("cancelled") and cable_levels()==(1,1) and''',
        '''option=st.get("option") is gap
    require((gap.get("confirmed") if option else gap.get("released")) and not gap.get("cancelled") and cable_levels()==(1,1) and''')
    b=once(b,'''    sampler.detached=False
    del st["physical"]''',
        '''    if option:
        require(read_option()==NORMAL and statnum("hd_status_accepts")==gap["count"]+1,"early audio changed")
        st.update(power=(1,1))
        st.pop("option_pending",None)
        del st["option"]
    else:
        sampler.detached=False
        del st["physical"]''')
    check(source("core_session.py") in b and all(b.count(k)==s.count(k.encode()) for k in
        ("setConfigs","service_update(","updateEdid","setSystemSettings",'"launch"',"insmod")),"scope")
    compile(b,"<rapid return>","exec")
    return b.encode("ascii"),ref
if __name__=="__main__":owner(*sys.argv[1:],prepare=fast)
