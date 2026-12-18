"""Append to the passive reader. Only the preselected source may be changed."""
import signal,select

PCM=["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]
HOME="com.webos.app.hdmi1"

def service_update(p,block,reset):
    require(p==PORT and p in (1,3) and block in (BLOCKS[ORIGINAL],BLOCKS[TRIAL]),"port or block")
    values={"earc_audio":block,"hpd_reset":reset}
    return request_audio("updateEdid","eim",{"id":"HDMI_"+str(p),
                         "values":json.dumps(values,separators=(",",":"))})

def dynamic_target(e):
    a,=[v for v in e["data"] if v["inputPort"]==PORT]
    b,=[v for v in e["deviceInfo"] if v["inputPort"]==PORT and v["outputType"]=="external_arc"]
    require(e["returnValue"] and a["ctrlType"]==2 and b["dynamicEdid"] and
            a["sads"]==b["SADs"]==BLOCKS[ORIGINAL] and a["sadb"]==b["SADB"]=="835f0000","dynamic profile")

def confirm(x):
    require(x["profile"]==REF["profile"] and x["menu"]==REF["menu"] and x["absent"] and
            x["services"]==REF["services"] and x["cache"]==REF["cache"] and
            x["front"]==HOME and (x["row"][1:12]==PCM or (MODE=="movie" and
            x["row"][1] in ("NO_AUDIO","PCM") and x["row"][8:10]==["On","0"])),"TV baseline")
    dynamic_target(x["edid"])

def controls():
    return dict(db=db_digest(),services=identity_services(),cache=cache_check(),menu=sound_items(),
                config=profile(),connected=receiver(),templates=arc_template(),edid=edid_records(),
                absent=audio_absent(),front=foreground(),ports=[edid_digest(i) for i in range(1,5)])

def check_other(x):
    require(x["front"]==HOME and x["absent"] and all(x[k]==REF[k] for k in ("menu","services","cache"))
        and all(x[k]==REF["profile"][k] for k in ("db","config","connected","templates"))
        and all(a==b for i,(a,b) in enumerate(zip(x["ports"],REF["profile"]["ports"]),1) if i!=PORT),
        "unrelated state changed")
    dynamic_target(x["edid"])

def observe_for(r,seconds,phase,expect=None):
    end=CLOCK()+int(1e6*seconds)
    while True:
        try:d=edid_digest(PORT)
        except Exception:d=None
        try:row=read_state()
        except Exception:row=None
        try:
            h=values("hdmi")
            info=[h.get(k) for k in ("HDMIConnected","AudioData","N","CTS")]
        except Exception:info=None
        r["samples"].append([CLOCK(),phase,d,row,info])
        if expect is not None:require(d==expect,"unexpected EDID during "+phase)
        if CLOCK()>=end:break
        time.sleep(.35)

def restore():
    try:
        if SWITCH and foreground() in ("com.webos.app.hdmi2","com.webos.app.hdmi3"):
            require(lg_app("launch",1)["ok"],"return to HDMI 1")
            time.sleep(2)
    finally:
        service_update(PORT,BLOCKS[ORIGINAL],True)
    for _ in range(14):
        try:
            if edid_digest(PORT)==REF["profile"]["ports"][PORT-1]:return
        except Exception:pass
        time.sleep(.25)
    raise ValueError("stock readback")

def timer(read_fd,write_fd):
    os.close(write_fd)
    try:
        limit=215 if MODE=="movie" else 85 if SWITCH else 36
        if select.select([read_fd],[],[read_fd],limit)[0] and os.read(read_fd,1)==b"D":
            os._exit(0)
        restore()
        os._exit(2)
    except BaseException:os._exit(3)

def test_window():
    for sig in (signal.SIGHUP,signal.SIGPIPE,signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    system_check()
    require(PORT in (1,3) and (PORT==1 or not SWITCH),"plan")
    start=snapshot_hdmi()
    confirm(start)
    r=dict(before=start,samples=[],errors=[],calls=[],port=PORT,mode=MODE)
    old=REF["profile"]["ports"][PORT-1]
    proposed=old if MODE=="same" else TARGET
    a,b=os.pipe()
    pid=os.fork()
    if pid==0:timer(a,b)
    os.close(a)
    t0=CLOCK()
    try:
        r["calls"].append([CLOCK(),MODE])
        r["reply"]=service_update(PORT,BLOCKS[ORIGINAL if MODE=="same" else TRIAL],True)
        observe_for(r,1.6,"apply")
        r["active"]=controls()
        check_other(r["active"])
        require(r["active"]["ports"][PORT-1]==proposed,"target readback")
        observe_for(r,3 if MODE in ("same","movie") else 10,"holding",proposed)
        if MODE=="movie":
            movie_rounds(r,t0)
        elif SWITCH:
            require(CLOCK()-t0<22000000 and read_state()[1:12]==PCM and foreground()==HOME
                    and values("hdmi")["AudioData"]=="1","handoff")
            r["calls"].append([CLOCK(),"hdmi2"])
            require(lg_app("launch",2)["ok"],"away")
            observe_for(r,2,"leaving",proposed)
            require(foreground()=="com.webos.app.hdmi2","HDMI 2")
            observe_for(r,28,"away",proposed)
            r["calls"].append([CLOCK(),"hdmi1"])
            require(lg_app("launch",1)["ok"],"back")
            observe_for(r,10,"return",proposed)
            r["returned"]=controls()
            check_other(r["returned"])
            require(r["returned"]["ports"][0]==proposed,"changed at return")
    except BaseException as exc:r["errors"].append(["action",type(exc).__name__,str(exc)[:110]])
    finally:
        try:
            r["calls"].append([CLOCK(),"restore"])
            restore()
            os.write(b,b"D")
        except BaseException as exc:r["errors"].append(["restore",type(exc).__name__,str(exc)[:110]])
        finally:
            os.close(b)
            r["watchdog"]=os.waitpid(pid,0)[1]>>8
    try:
        observe_for(r,6,"restored")
        r["after"]=snapshot_hdmi()
        confirm(r["after"])
    except Exception as exc:r["errors"].append(["after",type(exc).__name__,str(exc)[:110]])
    return r
