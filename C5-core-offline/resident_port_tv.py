"""RAM session for one previously verified dynamic HDMI 1 input.
The EIM service controls the EDID. Keep the driver and source deadlines independent.
"""
def current_route(want):
    state=controls()
    if "GATED" in globals() and want==DTS_LINK:
        require(state["front"]==HOME and state["absent"] and all(state[k]==REF[k] for k in ("menu","services","cache"))
            and all(state[k]==v for k,v in GATED.items()),"unexpected guarded profile")
        dynamic_target(state["edid"])
    else:check_other(state)
    require(state["ports"][0]==want,"HDMI 1 capabilities")
    return {k:state[k] for k in ("config","connected","db","templates","ports")}

def stable_port(want):
    until=CLOCK()+10500000
    good=None
    while CLOCK()<until:
        try:
            h=raw("/proc/lgtv-driver/hdmi_status/hdmi.p3").splitlines()
            if edid_digest(1)==want and b"link_hpd:1" in h and b"link_video_width:3840" in h:
                if good is None:good=CLOCK()
                if CLOCK()-good>=1250000:return current_route(want)
            else:good=None
        except (OSError,KeyError,ValueError):good=None
        time.sleep(.23)
    raise ValueError("HDMI 1 did not settle")

def only_when_unloaded():
    until=CLOCK()+18000000
    while not audio_absent() and CLOCK()<until:time.sleep(.30)
    require(audio_absent(),"driver not released")

def profile_owner(baseline,rd,wr,live):
    start=CLOCK()
    r=dict(updated=False,restored=False,requests=[])
    alarm=None
    try:
        require(live and PORT==1 and baseline==REF["profile"]==current_route(STOCK_LINK),"initial route")
        if "GATED" in globals():
            model_prepare()
            alarm=model_alarm(860,(rd,wr))
            model_on(r)
            require(edid_digest(1)==STOCK_LINK,"unexpected change on HDMI 1")
        r["updated"]=True
        r["requests"].append([CLOCK(),"trial"])
        service_update(1,BLOCKS[TRIAL],True)
        time.sleep(2.1)
        trial=stable_port(DTS_LINK)
        r["ready_us"]=CLOCK()-start
        send_result(wr,dict(ready=True,temporary=trial,ready_us=r["ready_us"]))
        r["returned"]=repeat_release(rd,54,False)==b"R"
    except BaseException as e:r["error"]=type(e).__name__+" "+str(e)[:100]
    finally:
        try:
            if alarm is not None:
                try:
                    if not r.get("returned"):time.sleep(4)
                    only_when_unloaded()
                finally:model_end(alarm,r)
            if r["updated"]:
                if alarm is None and not r.get("returned"):time.sleep(4)
                only_when_unloaded()
                # Avoid clobbering an unrelated routing change. Neither a pause nor
                # a completed switch is a reason to reassert the announcement.
                link=edid_digest(1)
                require(link in (STOCK_LINK,DTS_LINK),"unexpected HDMI 1 bytes")
                if link==DTS_LINK:
                    r["requests"].append([CLOCK(),"stock"])
                    service_update(1,BLOCKS[ORIGINAL],True)
                    time.sleep(2.1)
            r["final"]=stable_port(STOCK_LINK)
            r["restored"]=r["final"]==baseline
        except BaseException as e:r["restore_error"]=type(e).__name__+" "+str(e)[:120]
        r["elapsed_us"]=CLOCK()-start
        try:send_result(wr,dict(profile_end=r))
        finally:os._exit(0)
