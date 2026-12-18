"""Add one return event handler to the HDMI 3 session. The stock driver package is unchanged."""
from fedora_resident import build_fed, owner, once, source, check, sys, get
from renew_source import AUTO, OPT

def scoped_audit(b):
    s=b.decode("ascii")
    old=source("card_session.py").split("def audit_log():")[1].split("def diagnostic_result")[0]
    s=once(s,"def audit_log():"+old,source("renew_audit_tv.py")+"\ndef audit_log():"+
           old.split("    return [s.split")[0]+"    return session_lines(rawlog)\n\n")
    s=once(s,"\nvlc_trial(VideoSession(","\nAUDIT_START=CLOCK()\nvlc_trial(VideoSession(")
    return s

def prepare():
    b,ref=build_fed()
    s=scoped_audit(b)
    context="\nOPT_DIGEST=%r\nAUTO_DIGEST=%r\n"%(OPT,AUTO)
    pre=source("fedora_watch_tv.py")
    cleaned=pre[:pre.index("def unclocked_core(")]+pre[pre.index("def trip_route("):]
    s=once(s,pre,context+cleaned+"\n"+source("renew_outputs_tv.py")+"\n"+
           source("renew_guard_tv.py")+"\n"+source("renew_edid_tv.py"))
    check(s.count("unclocked_core(")==2,"optical checks")
    s=s.replace("unclocked_core(","core_input_only(")
    s=once(s,"    row=trip_route(st,data,row,changed)\n    st[","    row=checked_route(st,data,row,changed)\n    st[")
    return with_sampler(b,s,ref,3)

def with_sampler(b,s,ref,port):
    check(port in (1,3),"measured ports")
    s=once(s,'    data["last_read"]=CLOCK()','    if "stop_clock" not in r:observe_return(st,data,row)\n    data["last_read"]=CLOCK()')
    original=source("vlc_repeat_tv.py")
    revised=once(original,"counters=check_active(False)","counters=sampler.read(s)")
    revised=once(revised,"resident_sample(r,tracker,s,counters)","resident_sample(r,tracker,s,counters)\n                    sampler.healthy()")
    s=once(s,original,source("renew_counters_tv.py")+"\n"+revised)
    s=once(s,':repeat_listen(r,driver,profile_pipe)',':guarded_listen(r,driver,profile_pipe)')
    check(s.count("service_update(")==4 and s.count(f"service_update({port},BLOCKS[TRIAL],True)")==2 and
          s.count(f"service_update({port},BLOCKS[ORIGINAL],True)")==1 and s.count("setConfigs")==1 and
          all(k not in s for k in ('"launch"','"restart"',"setSystemSettings","unclocked_core")) and
          revised in s and all(source(k) in s for k in ("core_session.py","resident_menu_tv.py")) and
          s.split("vlc_trial(VideoSession(")[1]==b.decode().split("vlc_trial(VideoSession(")[1],"resident scope")
    compile(s,"<C5 return observer>","exec")
    return s.encode("ascii"),ref

if __name__=="__main__":owner(*sys.argv[1:],prepare=prepare)
