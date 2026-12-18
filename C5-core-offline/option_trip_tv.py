"""In-memory HDMI 3 tests. One setting and its original value per child process."""
OPTION_KEYS=["inputAudioFormatHDMI3","soundOutputDigital","eArcSupport","soundOutput","prevSoundOutput",
             "avSync","avSyncBypassInput","avSyncBypass","avSyncSpdif"]
def option_values():
    reply=sound_call("getSystemSettings",dict(category="sound",keys=OPTION_KEYS))
    m=reply.get("settings",{})
    require(reply.get("returnValue") and all(k in m for k in OPTION_KEYS),"incomplete audio menu")
    return {k:m[k] for k in OPTION_KEYS}
def option_ui():
    d=sound_call("getSystemSettingDesc",dict(category="sound",keys=OPTION_KEYS))
    return {a["key"]:[a.get("ui",{}).get(k) for k in ("visible","active")] for a in d.get("results",[])}
def option_set(k,v):
    key,initial,away=TARGET
    require((k==key and v in (initial,away)) or (key=="soundOutput" and k=="prevSoundOutput"
            and v=="tv_external_speaker"),"out of scope")
    return sound_luna("setSystemSettings",dict(category="sound",settings={k:v})).get("returnValue") is True

def option_child(fd,old):
    # The child owns both requests. Its return does not depend on a laptop reply.
    events=[]
    errors=[]
    key,normal,away=TARGET
    def note(action,detail):
        events.append([CLOCK(),action,detail])
    try:
        require(foreground()==LG3 and option_values()==old,"menu changed before request")
        t=CLOCK()
        note("request",away)
        require(option_set(key,away),"request declined")
        note("reply",True)
        time.sleep(.85)
        current=option_values()
        note("target",current)
        require(current[key]==away,"setting did not apply")
        note("ui",option_ui())
        time.sleep(max(0,(t+5_000_000-CLOCK())/1e6))
    except Exception as e:errors.append(str(e)[:96])
    finally:
        for i in range(4):
            try:
                m=option_values()
                if m[key]==normal:break
                require(m[key]==away,"setting changed externally")
                if key in ("soundOutputDigital","avSyncBypassInput"):
                    require(foreground()==LG3,"input changed")
                note("return",normal)
                note("return_reply",option_set(key,normal))
            except Exception as e:note("retry",str(e)[:56])
            time.sleep(.75)
        try:
            time.sleep(.75)
            after=option_values()
            if (key=="soundOutput" and after[key]==normal and old["prevSoundOutput"]=="tv_external_speaker"
                    and after["prevSoundOutput"] in (normal,away)):
                note("history",option_set("prevSoundOutput",old["prevSoundOutput"]))
                time.sleep(.5)
                after=option_values()
            note("settled",after)
            require(after==old,"audio menu did not restore")
        except Exception as e:errors.append(str(e)[:92])
        os.write(fd,json.dumps([events,errors]).encode()+b"\n")
        os.close(fd)

def change_and_return(r):
    k,original,away=TARGET
    require(r["menu"]==REF["menu"] and foreground()==LG3,"menu baseline")
    old=r["options_before"]=option_values()
    ui=r["available"]=option_ui()
    require(old[k]==original and old["inputAudioFormatHDMI3"]=="bitstream" and
        old["soundOutput"]=="external_arc" and old["soundOutputDigital"]=="passThrough" and
        old["eArcSupport"]=="on" and (k!="soundOutput" or old["prevSoundOutput"] in choices("prevSoundOutput")),
        "not in normal HDMI 3 mode")
    require(ui.get(k,[False,False])[1] and {original,away}<=set(choices(k)),"setting unavailable")
    watch_route(r,1.5)
    signal_sample(r)
    rate="192000" if CODEC=="DTS_HD" else "48000"
    require(all(row[1:5]==[CODEC,rate,"HDMI_PORT1","1"] and row[7:10]==["0","On","0"]
            for row in r["rows"][-5:]) and r["signal"][-1][3:7]==[PROFILE["ports"][2],"eARC","1","1"]
            and live_id()==r["instance"],"no stable baseline")
    if CODEC!="PCM":
        require(r["instance"] and r["signal"][-1][2]==r["signal"][0][2]+1 and
            any("eARC Output Format : 1, "+rate in s for s in r["out"]),"missing encoded output")
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(rd)
        try:option_child(wr,old)
        finally:os._exit(0)
    os.close(wr)
    try:
        watch_route(r,18 if CODEC=="PCM" else 30)
    finally:
        try:
            require(select.select([rd],[],[],16)[0],"menu rollback timeout")
            r["events"],problems=json.loads(os.read(rd,8192))
            r["errors"].extend(problems)
        finally:
            os.close(rd)
            r["menu_owner"]=os.waitpid(pid,0)[1]>>8
    r["options_after"]=option_values()
    require(old==r["options_after"] and r["menu"]==sound_items() and foreground()==LG3,"HDMI 3 state")
