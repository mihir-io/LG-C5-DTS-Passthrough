"""Record the return of both HDMI signal levels when LG renegotiates eARC."""
from option_probe import observer, probe, once, source, checked, program, check, OUT, sys, re

def observe_levels(codec):
    b=observer(codec,"earc").decode("ascii")
    levels=source("join_route_tv.py").split("def cable_levels():")[1].split("def cable_kind")[0]
    b=once(b,"def signal_sample(r):","def cable_levels():"+levels+"def signal_sample(r):")
    b=once(b,"        row=selected_audio()",'''        row=selected_audio()
        state=cable_levels()
        r.setdefault("levels",[]).append([row[0],state])
        if state[1]==0 and (len(r["levels"])<2 or r["levels"][-2][1][1]==1):
            r.setdefault("sink_loss",[]).append([CLOCK(),foreground(),option_values()])''')
    check(b.count("setSystemSettings")==1 and "updateEdid" not in b and "setConfigs" not in b,"scope")
    compile(b,"<eARC handshake>","exec")
    return b.encode("ascii")

def run(pipe,pin,tag,codec,session=None):
    check(re.fullmatch("opt-arc[0-9]+",tag) and (codec=="PCM")== (session is None),"eARC control")
    player=program
    if session:
        from earc_option import handshake
        from option_resident import source_for
        f=OUT/("fed-"+session+".active")
        check(re.fullmatch("auto[0-9]+",session) and f.read_text()==checked(handshake()[0]) and
              not f.with_suffix(".stop").exists() and not f.with_suffix(".fault").exists(),"owner")
        player=lambda fmt:source_for(fmt,"earc")
    probe(pipe,pin,tag,codec,"earc",session,observer=observe_levels(codec),player_factory=player)

if __name__=="__main__":run(*sys.argv[1:])
