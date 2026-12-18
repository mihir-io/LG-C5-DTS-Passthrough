"""TV-side single setting test on HDMI 3. The child owns both writes and the return timer."""
PORT_DIM={"gameInput":"hdmi3"}

def d_read():
    opt=sound_call("getSystemSettings",dict(category="other",keys=["uhdDeepColor","gameOptimization"],dimension=PORT_DIM))
    require(opt.get("returnValue") and opt.get("dimension")==PORT_DIM,"HDMI 3 dimensions")
    cur=sound_call("getSystemSettings",dict(category="other",keys=["uhdDeepColor","gameOptimization"]))
    pic=sound_call("getSystemSettings",dict(category="picture",keys=["pictureMode","pcMode"]))
    pc=sound_call("getSystemSettings",dict(category="other",keys=["hdmiPcMode","444BypassHDMI3"]))["settings"]
    sm=sound_call("getSystemSettings",dict(category="sound",keys=["soundMode","inputAudioFormatHDMI3","soundOutputDigital","eArcSupport","soundOutput"]))["settings"]
    icon=devices()["devices"]["settings"]
    for k in ("hdmiPlugIn","hdmiSignalExist","connected"):icon.pop(k,None)
    return dict(port=opt["settings"],current=cur["settings"],scope=cur.get("dimension"),
                pc=json.loads(pc["hdmiPcMode"]),bypass=pc["444BypassHDMI3"],picture=pic["settings"],icon=icon,sound=sm)

def d_selected(v):
    return v["scope"]==PORT_DIM and v["current"]==v["port"]

def d_status():
    x=sound_call("getSystemSettings",dict(category="other",keys=[DISPLAY_KEY],dimension=PORT_DIM))
    require(x.get("dimension")==PORT_DIM and x.get("returnValue"),"selector")
    return x["settings"][DISPLAY_KEY]

def d_write(value):
    require((DISPLAY_KEY,DISPLAY_START,DISPLAY_TARGET) in (("gameOptimization","on","off"),("uhdDeepColor","4k","off"))
            and value in (DISPLAY_TARGET,DISPLAY_START),"unexpected HDMI setting")
    reply=sound_luna("setSystemSettings",dict(category="other",settings={DISPLAY_KEY:value},dimension=PORT_DIM))
    return reply.get("returnValue") is True

def d_value(v):
    return v["port"][DISPLAY_KEY]

def d_pre(v):
    desc=sound_call("getSystemSettingDesc",dict(category="other",keys=[DISPLAY_KEY]))
    item,=[d for d in desc["results"] if d["key"]==DISPLAY_KEY]
    require(item["dimension"]==["gameInput"] and item["ui"]["active"] and
            {x["value"] for x in item["values"]["arrayExt"] if x.get("active")}=={DISPLAY_START,DISPLAY_TARGET},"control unavailable")
    return item["ui"]

def d_child(fd,old):
    events=[]
    errors=[]
    def event(k,v):
        events.append([CLOCK(),k,v])
    attempted=False
    try:
        require(foreground()==LG3 and d_status()==DISPLAY_START and d_read()==old,"display changed before request")
        t=CLOCK()
        event("request",DISPLAY_TARGET)
        attempted=True
        event("reply",d_write(DISPLAY_TARGET))
        require(events[-1][2],"option declined")
        time.sleep(1.45)
        v=d_read()
        event("target",v)
        require(d_value(v)==DISPLAY_TARGET and d_status()==DISPLAY_TARGET,"target not read back")
        time.sleep(max(0,(t+DISPLAY_DWELL-CLOCK())/1e6))
        event("held",d_status())
        event("away_bytes",port_bytes(3).hex())
    except Exception as e:errors.append(str(e)[:100])
    finally:
        if attempted:
            for _ in range(5):
                try:
                    if d_status()==DISPLAY_START:break
                    event("return",DISPLAY_START)
                    event("return_reply",d_write(DISPLAY_START))
                except Exception as e:event("retry",str(e)[:72])
                time.sleep(.65)
        try:
            require(d_status()==DISPLAY_START,"restore did not take effect")
            event("restored",d_status())
        except Exception as e:errors.append(str(e)[:100])
        os.write(fd,json.dumps([events,errors],separators=(",",":")).encode()+b"\n")
        os.close(fd)

def display_trial(r):
    v=r["display_before"]=d_read()
    require(d_selected(v) and d_value(v)==DISPLAY_START and v["port"]=={"uhdDeepColor":"4k","gameOptimization":"on"}
         and not v["pc"]["hdmi3"] and not v["picture"]["pcMode"]["hdmi3"] and v["icon"]==DISPLAY_ICON
         and v["sound"]["inputAudioFormatHDMI3"]=="bitstream" and v["sound"]["soundOutputDigital"]=="passThrough"
         and v["sound"]["soundOutput"]=="external_arc" and v["sound"]["eArcSupport"]=="on"
         and r["menu"]==REF["menu"],"HDMI 3 display baseline")
    r["ui"]=d_pre(v)
    watch_route(r,1.3)
    signal_sample(r)
    hz="192000" if CODEC=="DTS_HD" else "48000"
    require(all(x[1:5]==[CODEC,hz,"HDMI_PORT1","1"] and x[7:10]==["0","On","0"] for x in r["rows"][-5:])
            and r["signal"][-1][3:7]==[PROFILE["ports"][2],"eARC","1","1"]
            and min(map(int,r["signal"][-1][7:9]))>0 and live_id()==r["instance"],"input not stable")
    if CODEC!="PCM":
        require(accept_count()==r["signal"][0][2]+1 and any("eARC Output Format : 1, "+hz in l for l in r["out"]),"encoded output absent")
    rd,wr=os.pipe()
    child=os.fork()
    if not child:
        os.close(rd)
        try:d_child(wr,v)
        finally:os._exit(0)
    os.close(wr)
    try:
        watch_route(r,DISPLAY_SECONDS)
    finally:
        try:
            require(select.select([rd],[],[],20)[0],"display child timeout")
            r["events"],issues=json.loads(os.read(rd,16384))
            r["errors"].extend(issues)
        finally:
            os.close(rd)
            r["menu_owner"]=os.waitpid(child,0)[1]>>8
    r["display_after"]=d_read()
    require(r["display_after"]==v and d_status()==DISPLAY_START and sound_items()==REF["menu"] and foreground()==LG3,
            "display or route did not return")
