"""Bind the Rust supervisor to the C5's existing eARC driver owner and samplers."""
from rust_host import once,payload,file
from timing_owner import repaired,owner
import sys

def prepared():
    original,reference=repaired()
    s=original.decode("ascii")
    def edit(a,b):
        nonlocal s
        s=once(s,a,b)

    # The high-rate emergency sampler remains independent. Never run IPC,
    # issue a service request or wait for the supervisor under sampler.lock.
    edit("        tracker=resident_start(r)",'''        tracker=resident_start(r)
        global native
        native=Native(r)
        try:native.send(tracker["identity"],"open",["opened"],mode="earc",window=r["driver"]["window"])
        except BaseException:
            native.finish()
            raise''')
    edit('    finally:\n        if not r.get("source_done"):\n            time.sleep(max(0,(finish-CLOCK())/1e6))\n            r["errors"].append("no confirmed source return")\n\n\nVLC_MANUAL=True', '''    finally:
        if resident:
            try:
                if r.get("source_done") and not r.get("errors"):
                    native.send(os.stat(MODULE).st_ino,"close",["release"])
            finally:native.finish()
        if not r.get("source_done"):
            time.sleep(max(0,(finish-CLOCK())/1e6))
            r["errors"].append("no confirmed source return")


VLC_MANUAL=True''')
    edit('            if resident and renew and tracker.get("option",{}).get("timing_window",{}).get("candidate"):',
         '            if resident and renew and not native.renew:')
    edit('        timing=data.setdefault("menu_timing",[])','''        if st.get("identity") is not None:
            native.send(os.stat(MODULE).st_ino,"menu",["refresh"],since=result["since"],
                issued=result["issued"],reply=at,retried=bool(result.get("retried")))
        timing=data.setdefault("menu_timing",[])''')
    edit('                    resident_sample(r,tracker,s,counters)\n                    sampler.healthy()',
         '''                    native.renew=False
                    native.send(os.stat(MODULE).st_ino,"stats",["watch"],stats=counters)
                    returning=tracker.get("option",{}).get("mode")=="earc"
                    resident_sample(r,tracker,s,counters)
                    if returning and not tracker.get("option"):
                        # The input sample predated confirmation. Do not send
                        # the old Off flag with the newly accepted counter.
                        s=read_state()
                        require(s[8:10]==["On","0"],"eARC changed at handover")
                        counters=sampler.read(s)
                    rs_observe(tracker,s,counters)
                    sampler.healthy()''')
    # Input selection and EDID repair may run only with the decision process
    # alive and current. Keep the existing independent C5 preimage checks.
    edit('    job["sent"]=CLOCK()', '''    rs_publish(job,out,port,menu)
    job["sent"]=CLOCK()''')
    edit('        gap.update(observed=block,stable=t)', '''        rs_observe_profile(gap,block)
        gap.update(observed=block,stable=t)''')
    edit('    st.update(menu=menu,menu_at=CLOCK(),selected=port,trial_seen=CLOCK(),keys=None,refresh=True)\n    sleep_note(st,data,"rejoined",[gap["mode"],st["identity"],bool(gap.get("sent")),gap["count"]])',
         '''    rs_rejoined(gap,block)
    st.update(menu=menu,menu_at=CLOCK(),selected=port,trial_seen=CLOCK(),keys=None,refresh=True)
    sleep_note(st,data,"rejoined",[gap["mode"],st["identity"],bool(gap.get("sent")),gap["count"]])''')
    edit('    if earc_hold(st,data,gap,current,power,row,now):return True','''    gap["rs_menu"]=current
    if earc_hold(st,data,gap,current,power,row,now):return True''')
    edit('        renew_note(data,"settling",[job["mode"],block])','''        rs_observe_profile(job,block)
        renew_note(data,"settling",[job["mode"],block])''')
    edit('            renew_note(data,"verified",job["mode"])','''            if not rs_rejoined(job,block):return
            renew_note(data,"verified",job["mode"])''')
    edit('    arm_earc_readback(st,gap,current,power,row,now)',
         '''    arm_earc_readback(st,gap,current,power,row,now)
    rs_early(gap)''')
    # A Luna call can straddle the 1.4 s boundary. An ineligible read
    # cannot replace the sampler's arm. Wait for the next fresh read.
    edit('        or not 1400000<CLOCK()-gap["return_at"]<7900000 or edid_digest(3)!=FED_TRIAL):',
         '''        or not 1400000<at-gap["return_at"]<7900000
        or not 1400000<CLOCK()-gap["return_at"]<7900000 or edid_digest(3)!=FED_TRIAL):''')
    edit('    if gap["mode"]=="earc" and not confirm_earc(st,data,gap):return True',
         '''    if gap["mode"]=="earc":
        rs_early(gap)
        if not confirm_earc(st,data,gap):return True
        rs_early(gap,True)''')
    edit('    gap.get("timing_window",{})["checked_output"]=[when,CLOCK(),row[1],row[2]]',
         '''    rs_output(gap,row,h,logs)
    gap.get("timing_window",{})["checked_output"]=[when,CLOCK(),row[1],row[2]]''')
    edit('    gap.setdefault("confirmed",ports[0])','''    # End fast Off monitoring on the same fresh read as a regular
    # On transition, before blocking on LG's full control record.
    live_row=read_state()
    require(live_row[8:10]==["On","0"] and
            sampler.read(live_row)["hd_status_accepts"]==gap["count"]+1,"eARC handover")
    gap.setdefault("confirmed",ports[0])''')
    # The stock eARC template refresh can finish just ahead of getARCState.
    # Only re-read status after rollback. Never repeat a write or skip a check.
    edit('def final_record_sync(r,baseline):\n    x=controls()', '''def stock_readback():
    for attempt in range(3):
        try:return controls()
        except ValueError as e:
            if str(e)!="receiver" or attempt==2:raise
            time.sleep(.45)

def final_record_sync(r,baseline):
    x=stock_readback()''')
    edit("\nvlc_trial(VideoSession(","\n"+file("rust_earc_tv.py")+"\nvlc_trial(VideoSession(")
    s=payload(True)+s
    for token in ("service_update(","updateEdid","setSystemSettings","setConfigs","insmod","rmmod","driver.cmd"):
        if s.count(token)!=original.decode("ascii").count(token):
            raise ValueError(("expanded scope",token))
    compile(s,"<native eARC>","exec")
    return s.encode("ascii"),reference

if __name__=="__main__":
    owner(*sys.argv[1:],prepare=prepared)
