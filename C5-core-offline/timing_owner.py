"""Latest C5 HDMI 3 supervisor. Historical builders remain reproducible."""
from dwell_owner import extended,once,owner,source,check,sys

def repaired():
    original,ref=extended()
    b=original.decode("ascii")
    b=once(b,"class OpticalSampler:",source("timing_return_tv.py")+"\nclass OpticalSampler:")
    b=once(b,'0<=v[2]-self.baseline[2]<=9 and v[3]==self.baseline[3] and',
           '0<=v[2]-self.baseline[2]<=9 and admit_candidate(w,v,self.baseline,now) and')
    b=once(b,'    dwell_clock(st,data,gap,current,block,power,row)',
           '''    arm_earc_readback(st,gap,current,power,row,now)
    dwell_clock(st,data,gap,current,block,power,row)''')
    b=once(b,'def returning_input(st,data,gap,counts):','''def returning_input(st,data,gap,counts):
    if gap["mode"]=="earc" and not confirm_earc(st,data,gap):return True''')
    b=once(b,'    if x["templates"]==NATIVE:sleep_note(st,data,"LG regenerated DTS",x["ports"])\n    st.update(menu=JOIN_CANARY',
           '''    if option and gap["mode"]=="earc":confirm_earc_stream(gap,row,h)
    if x["templates"]==NATIVE:sleep_note(st,data,"LG regenerated DTS",x["ports"])
    st.update(menu=JOIN_CANARY''')
    b=once(b,'            if not stop and renew and CLOCK()<latest-20000000:',
           '''            if resident and renew and tracker.get("option",{}).get("timing_window",{}).get("candidate"):
                renew=False
            if not stop and renew and CLOCK()<latest-20000000:''')
    # The main loop used to sleep for another 780ms at age ~1s on HDMI 1,
    # dispatching the settings read at 1.7-1.9s. A blank first reply during
    # an input launch could consume the remaining freshness allowance.
    # Schedule by the actual next due time, without extending either limit.
    b=once(b,'    period=650000 if st["selected"] in ("2","3") else 1200000',
           '    period=650000 if st["selected"] in ("1","2","3") else 1200000')
    b=once(b,'    return .12 if now<st.get("watch_close",0) else .78',
           '''    if now<st.get("watch_close",0):return .12
    if st.get("selected")=="1":
        return max(.035,min(.65,(st["menu_at"]+650000-now)/1e6))
    return .78''')
    b=once(b,'        result={}\n        worker=threading.Thread(target=menu_query',
           '''        result={"since":st["menu_at"],"issued":now,"from":st["selected"]}
        worker=threading.Thread(target=menu_query''')
    b=once(b,'    at,menu,port=result["value"]\n    if (port=="3"',
           '''    at,menu,port=result["value"]
    if "issued" in result:
        timing=data.setdefault("menu_timing",[])
        timing.append([result["since"],result["issued"],at,now,result["from"],port,bool(result.get("retried"))])
        if len(timing)>1600:del timing[:200]
    if (port=="3"''')
    # A foreground query that finally completed after expiry must not
    # validate an old reading. Use the same limits as the in-flight query.
    b=once(b,'        timing=data.setdefault("menu_timing",[])',
           '''        deadline=(min(result["issued"]+4000000,result["since"]+5000000)
                  if result.get("retried") else result["since"]+4000000)
        require(result["issued"]<=at<=now<deadline,"expired menu response")
        timing=data.setdefault("menu_timing",[])''')
    check(source("core_session.py") in b and all(b.count(k)==original.count(k.encode()) for k in
        ("setConfigs","service_update(","updateEdid","setSystemSettings",'"launch"',"insmod","rmmod",
         "driver.cmd","profile_pipe","16000000","gap.get(\"elapsed\",0)")),"scope")
    compile(b,"<C5 timing>","exec")
    return b.encode("ascii"),ref

if __name__=="__main__":owner(*sys.argv[1:],prepare=repaired)
