"""Automatic EDID reconciliation for this C5 and its validated HDMI 3 endpoint."""
def renew_note(data,what,value):
    record=[CLOCK(),what,value]
    data.setdefault("edid_events",[]).append(record)
    notify("edid_event",record)

def renew_preflight(dst):
    # Read-only. Writes are confined to the lease-owning sampler, never this worker.
    try:
        snap=controls()
        dynamic_target(snap["edid"])
        dst["value"]=snap
    except Exception as e:dst["error"]=str(e)[:90]

def permit_snapshot(x):
    require(x["front"]=="com.webos.app.hdmi3" and not x["absent"] and
            all(x[k]==REF[k] for k in ("menu","services","cache")) and
            all(x[k]==v for k,v in GATED.items() if k!="ports") and
            x["ports"]==GATED["ports"][:2]+[FED_ORIG]+GATED["ports"][3:],"unrelated control changed")

def update_return(st,data,job):
    result=job["result"]
    require("value" in result and CLOCK()-job["start"]<2400000,
            "control read failed "+result.get("error",""))
    permit_snapshot(result["value"])
    require(receiver()==GATED["connected"],"receiver changed")
    at,menu,port=menu_result()
    out=output_ports()
    require(port=="3" and menu==["external_arc","passThrough","on"] and
            out[1][:4]==["0","0","0","1"] and out[2][:3]==["1","1","0"] and out[3][0]=="On" and
            read_state()[8:10]==["On","0"] and edid_digest(3)==FED_ORIG and
            os.stat(MODULE).st_ino==st["identity"] and CLOCK()-at<360000 and
            CLOCK()-job["start"]<2600000,"stale or changed route")
    # Commit consumption before sending. A lost reply cannot cause a second pulse.
    job["sent"]=CLOCK()
    st["restored_at"]=job["sent"]
    renew_note(data,"send",[job["mode"],st["identity"],out,job["stable"]])
    service_update(3,BLOCKS[TRIAL],True)
    renew_note(data,"ack",job["mode"])

def observe_return(st,data,row):
    # Only a positively observed menu excursion with its known EDID can arm this.
    # An idle source, a port switch or stock bytes alone never arm a repair.
    tick=CLOCK()
    port=st["selected"]
    job=st.get("recover")
    if port!="3":
        st.pop("trial_seen",None)
        if job:
            renew_note(data,"cancel","left HDMI 3")
            st.pop("recover")
        return
    menu=st["menu"]
    original=menu==["external_arc","passThrough","on"] and row[8:10]==["On","0"] and "opt_at" not in st
    block=edid_digest(3)
    if job and "sent" in job:
        require(tick-job["sent"]<3800000,"EDID refresh unconfirmed")
        if block==FED_TRIAL:
            renew_note(data,"verified",job["mode"])
            st.pop("recover")
            st["trial_seen"]=tick
        return
    if not job:
        if original and block==FED_TRIAL:
            st["trial_seen"]=tick
            return
        if ("trial_seen" not in st or tick-st["trial_seen"]>3800000 or
            tick-st.get("restored_at",-20000000)<9000000):return
        if menu[0]=="external_optical" and block==OPT_DIGEST and st.get("verified_opt"):
            mode="optical"
        elif menu==["external_arc","auto","on"] and block==AUTO_DIGEST:
            mode="auto"
        else:return
        st.pop("trial_seen")
        st["recover"]=dict(armed=tick,mode=mode)
        renew_note(data,"armed",[mode,block])
        return
    if tick-job["armed"]>=24000000:
        st.pop("recover")
        renew_note(data,"cancel","expired")
        return
    if original and block==FED_TRIAL:
        st.pop("recover")
        renew_note(data,"cancel","already advertised")
        return
    expected=OPT_DIGEST if job["mode"]=="optical" else AUTO_DIGEST
    if block not in (expected,FED_ORIG) or (menu[0]=="external_optical" and job["mode"]!="optical"):
        st.pop("recover")
        renew_note(data,"cancel","unexpected capability or setting")
        return
    eligible=original and block==FED_ORIG and tick-st["menu_at"]<1500000
    if not eligible:
        if "worker" in job:
            st.pop("recover")
            renew_note(data,"cancel","left during verification")
        else:job.pop("stable",None)
        return
    if "stable" not in job:
        job["stable"]=tick
        renew_note(data,"settling",[job["mode"],block])
        return
    if tick-job["stable"]<1450000:return
    if "worker" not in job:
        require(st["menu_at"]>job["stable"],"no fresh menu")
        job.update(result={},start=tick)
        job["worker"]=threading.Thread(target=renew_preflight,args=(job["result"],),daemon=True)
        job["worker"].start()
        return
    if job["worker"].is_alive():
        require(tick-job["start"]<2400000,"control worker timed out")
        return
    job["worker"].join()
    update_return(st,data,job)
