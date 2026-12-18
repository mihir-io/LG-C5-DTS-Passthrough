"""Operator-confirmed test controller for the two physical reconnections."""
from cable_probe import monitor,run,sys,source,check,once
def join_monitor(kind):
    check(kind in ("active","orei"),"test case")
    b=monitor().decode("ascii")
    extra=source("setting_trip_tv.py").split("def trip_owner(")[0]
    extra=extra[extra.index("def write_menu("):]
    extra=once(extra,'("external_optical","external_arc")','("external_arc",)')
    extra=once(extra,'"soundOutputDigital":("auto","passThrough"),','')
    before="def watch_cables():"
    b=once(b,before,"EXPECT=%r\n"%kind+extra+"\n"+source("join_probe_tv.py")+"\n"+before)
    b=once(b,'            row=selected_audio()', '            lab_level(r)\n            row=selected_audio()')
    b=once(b,'            elif ch==b"K":',
        '''            elif ch==b"J":
                require(active and "lost" in r and "confirmed" not in r,"unpaired cable acknowledgement")
                r["confirmed"]=CLOCK()
                lab_record(r,"operator confirmed",EXPECT)
            elif ch==b"K":''')
    b=once(b,'    if foreground()==LG3:', '    if foreground() in (LG3,"com.webos.app.home"):')
    if kind=="active":
        # The active-input controller cannot send any sound setting requests.
        b=b[:b.index("def write_menu(")]+b[b.index("LG_HOME="):]
        b=b[:b.index("    # An explicitly selected speaker")]+b[b.index("def watch_cables():"):]
    check(not any(k in b for k in ("setConfigs","updateEdid","invoke_package",'"restart"',"insmod"))
          and b.count("setSystemSettings")==int(kind=="orei"),"test boundary")
    compile(b,"<return observer>","exec")
    return b.encode("ascii")
if __name__=="__main__":run(*sys.argv[1:],join=True)
