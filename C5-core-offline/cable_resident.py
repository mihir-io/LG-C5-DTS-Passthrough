"""One supervised receiver disconnect. Keep the installed code path and counter limits intact."""
from renew_resident import prepare,source,once,check,owner,sys
def sink_prepare():
    raw,ref=prepare()
    initial=raw.decode("ascii")
    s=once(initial,"def resident_sample(",source("cable_sink_tv.py")+"\ndef resident_sample(")
    before="    row=checked_route(st,data,row,changed)\n    st["
    s=once(s,before,"    if bridge_wait(st,data,row,counters):return\n"+before)
    # A person reconnects the cable. Keep all the individual and total counter caps.
    # Once power returns the attached-sink negotiation has its own short deadline.
    s=once(s,'require(now-w["start"]<16000000 and all(',
           'if bridge_power():w.setdefault("rejoined",now)\n            require(now-w["start"]<385000000 and now-w.get("rejoined",now)<16000000 and all(')
    check(s.count("service_update(")==4 and s.count("setConfigs")==1 and
          not any(x in s for x in ('"launch"','"restart"',"setSystemSettings")) and
          source("core_session.py") in s and source("resident_menu_tv.py") in s and
          s.split("vlc_trial(VideoSession(")[1]==initial.split("vlc_trial(VideoSession(")[1],"scope")
    compile(s,"<receiver wait>","exec")
    return s.encode("ascii"),ref
if __name__=="__main__":owner(*sys.argv[1:],prepare=sink_prepare)
