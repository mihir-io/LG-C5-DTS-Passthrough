"""Autonomous return of HDMI 3 and its eARC receiver, with optional operator hold for tests."""
from join_resident import build_join,Confirmations,source,once,owner,check,sys

def routes(with_hold):
    t=source("join_route_tv.py")
    p=t.index("def permit_rejoin(")
    t=t[:p]+t[t.index("def sleep_note(",p):]
    t=once(t,'''        require(counters["hd_status_accepts"]==gap["count"]==statnum("hd_status_accepts"),
                "new output acceptance during disconnection")''',
             '''        if counters["hd_status_accepts"]!=gap["count"] or statnum("hd_status_accepts")!=gap["count"]:
            return finish_early_stream(st,data,gap)''')
    t=once(t,'    require(statnum("hd_status_accepts")==gap["count"],"activity before capability check")',
             '''    if statnum("hd_status_accepts")!=gap["count"]:
        require(block==FED_TRIAL,"source arrived during EDID decision")
        return False''')
    t=once(t,'        if not rejoin_when_ready(st,data,gap,row,port,menu,power):return True',
           '''        sync_route(st,data,gap,port,menu,power,at)
        if not rejoin_when_ready(st,data,gap,row,port,menu,power):return True''')
    extra=source("setting_trip_tv.py").split("def trip_owner(")[0]
    extra=extra[extra.index("def write_menu("):]
    extra=once(extra,'("external_optical","external_arc")','("external_arc",)')
    extra=once(extra,'"soundOutputDigital":("auto","passThrough"),','')
    return ("TEST_HOLD="+repr(with_hold)+"\n"+extra+"\n"+t+"\n"+source("autonomous_route_tv.py")+
            "\n"+source("autonomous_cleanup_tv.py")+"\n")

def assemble(with_hold=False):
    raw,ref=build_join()
    before=raw.decode("ascii")
    s=once(before,source("join_route_tv.py"),routes(with_hold))
    s=once(s,'if method not in ("getForegroundAppInfo","getAppInfo"):raise ValueError("method")',
             '''if method not in ("getForegroundAppInfo","getAppInfo","launch"):raise ValueError("method")
    if method=="launch" and number not in (1,3):raise ValueError("unexpected launch")''')
    hold='''                if resident and pending and cmd==b"C\\n":
                    gap=tracker.get("physical")
                    require(gap is not None and not gap.get("acknowledged"),"unpaired test release")
                    gap["acknowledged"]=CLOCK()
                    sleep_note(tracker,r["resident"],"operator release",True)
                    cmd=b"K\\n"
''' if with_hold else ""
    s=once(s,'''                if resident and pending and cmd in (b"A\\n",b"B\\n"):
                    permit_rejoin(tracker,cmd)
                    cmd=b"K\\n"
''',hold)
    s=once(s,'            r["final"]=stable_port(FED_ORIG)',
           '''                final_record_sync(r,baseline)
            r["final"]=stable_port(FED_ORIG)''')
    check(s.count("setSystemSettings")==2 and s.count("setConfigs")==1 and s.count("service_update(")==4
          and s.count('lg_app("launch",3)')==2 and s.count('lg_app("launch",1)')==2 and '"restart"' not in s
          and source("core_session.py") in s and "permit_rejoin(" not in s
          and s.split("vlc_trial(VideoSession(")[1]==before.split("vlc_trial(VideoSession(")[1],"scope")
    compile(s,"<autonomous TV supervisor>","exec")
    return s.encode("ascii"),ref

def test_recipe():return assemble(True)

class TestHold(Confirmations):
    def tick(self):
        # The lab signal contains no port, action, or codec.
        if super().tick()!=b"K":return b"C"
        return b"K"
if __name__=="__main__":owner(*sys.argv[1:],prepare=test_recipe,handshake=TestHold(sys.argv[3]))
