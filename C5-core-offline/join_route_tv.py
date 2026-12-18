"""Resident state is independent of the foreground and the selected output.
No input launches or settings writes. A physical return only authorizes a check.
"""
JOIN_CANARY=["external_arc","passThrough","on"]

def cable_levels():
    result=[]
    for p in (1,2):
        lines=raw("/proc/lgtv-driver/hdmi_status/hdmi.p%d"%p).splitlines()
        levels=[i for i in (0,1) if b"link_hdmi_5v:%d"%i in lines]
        require(len(levels)==1,"ambiguous 5V")
        result.append(levels[0])
    return tuple(result)

def cable_kind(old,new):
    if old==(1,1):
        if new==(0,1):return "active"
        # A sink change can briefly lower the source's 5V readback as LG rewrites EDID.
        if new[1]==0:return "orei"
    return None

def application_idle(port,menu):
    return port=="other" or menu[0]=="tv_speaker"

def permit_rejoin(st,cmd):
    mode={b"A\n":"active",b"B\n":"orei"}[cmd]
    gap=st.get("physical")
    require(gap and gap["mode"]==mode and not gap.get("confirmed"),"unpaired return")
    gap["confirmed"]=CLOCK()

def sleep_note(st,data,msg,payload):
    renew_note(data,msg,payload)
    st["last_note"]=CLOCK()

def lg_rebuilt(st,x):
    # The C5 rebuilt the capability templates itself when the receiver returned.
    # Accept the measured variant only as readback, never as a reason to write.
    if x.get("templates")!=NATIVE:return False
    require(st["physical"]["mode"]=="orei" and x["ports"]==NATIVE_PORTS and
            all(x[k]==v for k,v in GATED.items() if k not in ("ports","templates")),"changed native route")
    e=x["edid"]
    require(e["returnValue"] and sorted(e["data"],key=lambda v:v["inputPort"])==NATIVE_CONTROLS,
            "native control mismatch")
    outputs=sorted([z for z in e["deviceInfo"] if z["outputType"]=="external_arc"],key=lambda z:z["inputPort"])
    require([z["inputPort"] for z in outputs]==[1,2,3,4] and
            all(z["dynamicEdid"] and z["SADB"]=="835f0000" and z["SADs"]==v for z,v in zip(outputs,NATIVE)),
            "native template mismatch")
    return True

def check_join_snapshot(st,trial):
    # Read twice across the webOS queries so a lost input cannot inherit an old decision.
    start=CLOCK()
    x=controls()
    native=trial and lg_rebuilt(st,x)
    if not native:dynamic_target(x["edid"])
    require(CLOCK()-start<2400000 and cable_levels()==(1,1) and
            os.stat(MODULE).st_ino==st["identity"] and receiver()==GATED["connected"] and
            read_state()[8:10]==["On","0"] and output_ports()[2][:3]==["1","1","0"],
            "receiver or driver changed")
    if trial:
        require(x["front"]=="com.webos.app.hdmi3" and not x["absent"] and
                all(x[k]==REF[k] for k in ("menu","cache","services")) and
                (native or all(x[k]==v for k,v in GATED.items())) and edid_digest(3)==FED_TRIAL,"trial changed")
    else:permit_snapshot(x)
    return start,x

def rejoin_when_ready(st,data,gap,row,port,menu,power):
    t=CLOCK()
    if (not gap.get("confirmed") or power!=(1,1) or port!="3" or menu!=JOIN_CANARY
        or row[8:10]!=["On","0"] or output_ports()[2][:3]!=["1","1","0"]):
        gap.pop("stable",None)
        return False
    # A successful EDID update can momentarily drop HPD. Never send it again.
    block=edid_digest(3)
    if block not in (FED_ORIG,FED_TRIAL):
        gap.pop("stable",None)
        return False
    if gap.get("observed")!=block:
        gap.update(observed=block,stable=t)
        sleep_note(st,data,"observed",[gap["mode"],block])
        return False
    if t-gap.setdefault("stable",t)<1650000:return False
    if "sent" in gap and block!=FED_TRIAL:
        require(t-gap["sent"]<8500000,"EDID request not confirmed")
        return False
    if t-gap.get("checked",0)<1100000:return False
    gap["checked"]=t
    try:
        start,x=check_join_snapshot(st,block==FED_TRIAL)
    except (ValueError,KeyError,subprocess.SubprocessError) as e:
        problem=str(e)[:80]
        if gap.get("wait")!=problem:
            gap["wait"]=problem
            sleep_note(st,data,"waiting",[problem,block])
        return False
    require(statnum("hd_status_accepts")==gap["count"],"activity before capability check")
    if block==FED_ORIG:
        gap.update(result={"value":x},start=start)
        update_return(st,data,gap)
        return False
    if x["templates"]==NATIVE:sleep_note(st,data,"LG regenerated DTS",x["ports"])
    st.update(menu=menu,menu_at=CLOCK(),selected=port,trial_seen=CLOCK(),keys=None,refresh=True)
    sleep_note(st,data,"rejoined",[gap["mode"],st["identity"],bool(gap.get("sent")),gap["count"]])
    return True

def idle_sample(st,data,row,counters):
    now=CLOCK()
    power=cable_levels()
    old=st.get("power")
    st["power"]=power
    gap=st.get("physical")
    mode=cable_kind(old,power)
    if not gap and mode and st.get("selected")=="3" and st.get("menu")==JOIN_CANARY and (
            now-st.get("trial_seen",-5000000)<3700000 and "recover" not in st and "opt_at" not in st):
        count=st["previous_detail"]["hd_status_accepts"]
        gap=st["physical"]=dict(mode=mode,lost=now,count=count)
        st.pop("trial_seen",None)
        sleep_note(st,data,"detached",[mode,power,st["identity"],count])
    if gap:
        if (gap["mode"]=="active" and not power[1] and not gap.get("confirmed")
            and now-gap["lost"]<1600000):
            gap["mode"]="orei"
            sleep_note(st,data,"detached",["orei",power,st["identity"],gap["count"]])
        # No EDID publication during an absence, on an app, or on speaker fallback.
        # Auditing and both driver leases are serviced by the surrounding loop.
        require(counters["hd_status_accepts"]==gap["count"]==statnum("hd_status_accepts"),
                "new output acceptance during disconnection")
        if "query" in st:
            th,result=st["query"]
            if th.is_alive():
                require(now-st["issued"]<4200000,"expired menu worker")
                return True
            th.join()
            del st["query"]
        sampler.detached=gap["mode"]=="orei"
        if now-gap.get("read",0)<520000 and old==power:return True
        gap["read"]=now
        try:
            at,menu,port=menu_result()
        except (ValueError,subprocess.SubprocessError) as error:
            at,menu,port=CLOCK(),[None]*3,""
            gap["query_error"]=str(error)[:90]
        # During a webOS app launch there may briefly be no foreground ID.
        # This is not a valid route. Keep sampling with all commands inhibited.
        if not port or None in menu:
            if "unknown" not in gap:
                gap["unknown"]=at
                sleep_note(st,data,"switch pending",[port,menu,gap.get("query_error")])
            gap.pop("stable",None)
            require(at-gap["unknown"]<6500000,"incomplete app switch")
            return True
        gap.pop("unknown",None)
        if menu[0] not in ("external_arc","tv_speaker") or menu[1:]!=["passThrough","on"]:
            sleep_note(st,data,"unrecognized route",[port,menu])
            raise ValueError("unexpected settings while disconnected")
        view=[port,menu,power,row[8:10]]
        if view!=gap.get("view"):
            gap["view"]=view
            sleep_note(st,data,"idle",view)
        if gap["mode"]=="active" and now-gap["lost"]>=1600000:
            require(row[8:10]==["On","0"],"receiver lost during input test")
        if not rejoin_when_ready(st,data,gap,row,port,menu,power):return True
        sampler.detached=False
        del st["physical"]
        return True
    # An intentional TV speaker choice is not a request to select ARC.
    # Use positive confirmation of disconnected ARC before extending the off-state check.
    if "opt_at" not in st and (st.get("speaker") or row[8:10]!=["On","0"]):
        if st.get("speaker") and now-st["speaker"]<490000:return True
        at,menu,port=menu_result()
        if menu[0]=="tv_speaker":
            require(port and menu[1:]==["passThrough","on"] and row[9]=="1" and
                    output_ports()[2][:3]==["0","0","1"],"unverified TV speaker path")
            if "speaker" not in st:
                sleep_note(st,data,"speaker idle",[port,menu])
                st.pop("trial_seen",None)
            st["speaker"]=at
            sampler.detached=True
            return True
        if st.get("speaker"):
            require(menu==JOIN_CANARY and port,"unverified speaker exit")
            if row[8:10]!=["On","0"]:return True
            require(receiver()==GATED["connected"],"speaker exit receiver")
            st.pop("speaker")
            st.update(menu_at=at,menu=menu,selected=port,refresh=True)
            sampler.detached=False
    return False
