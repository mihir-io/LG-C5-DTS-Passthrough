"""A bounded change of LG Sound Out, with the return entirely owned by a C5 child."""
def reconnect_buds(addr):
    require(buds_target()==(addr,"disconnected"),"paired device changed")
    payload=shlex.quote(json.dumps({"address":addr},separators=(",",":")))
    cmd="/usr/bin/luna-send -w 3400 -n 1 luna://"+SRC+"/connect "+payload
    proc=subprocess.run(["/usr/bin/timeout","5","/usr/bin/script","-q","-e","-c",cmd,"/dev/null"],
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=6)
    try:return json.loads(proc.stdout).get("returnValue")
    except ValueError:return None

def option_child(fd,old):
    events=[]
    errors=[]
    def note(k,v):events.append([CLOCK(),k,v])
    try:
        a,state=buds_target()
        initial=buds_status(a)
        note("headphones",initial)
        require(initial["valid"] and not initial["playing"] and not initial["pending"],"Buds not idle")
        require(foreground()==LG3 and option_values()==old and sound_items()==PRIOR,"settings changed")
        t=CLOCK()
        note("request",TARGET[2])
        if state=="disconnected" and not initial["a2dp"] and not initial["source"]:
            note("connect",reconnect_buds(a))
            while CLOCK()-t<7400000:
                snap=buds_status(a)
                if buds_active(snap):break
                time.sleep(.25)
            require(buds_active(snap),"no A2DP reconnection")
            time.sleep(.32)
        else:require(state=="connected" and buds_active(initial),"unexpected device state")
        m=option_values()
        if m["soundOutput"]==TARGET[2]:note("reply",True)
        else:
            require(m==old and foreground()==LG3,"non-Bluetooth output selected")
            note("reply",option_set("soundOutput",TARGET[2]))
        require(events[-1][2],"Bluetooth request declined")
        t=CLOCK()
        time.sleep(.82)
        current=option_values()
        note("target",current)
        require(current["soundOutput"]==TARGET[2],"Bluetooth route not selected")
        while CLOCK()-t<4550000:
            snap=buds_status(a)
            actual=bt_read("com.webos.service.audio","getSoundOutput")
            note("bluetooth",[snap,actual.get("soundOutput"),read_state()[8:10]])
            require(buds_active(snap) and foreground()==LG3,"Bluetooth disconnected or input changed")
            time.sleep(.48)
        require(any(v[1]=="bt_soundbar" and v[2]==["Off","1"] for ts,k,v in events if k=="bluetooth"),
                "no Bluetooth routing confirmation")
        time.sleep(max(0,(t+5000000-CLOCK())/1e6))
    except Exception as e:errors.append(str(e)[:108])
    finally:
        try:
            restore_route(note)
            after=option_values()
            note("settled",after)
            require(after==old,"original audio settings")
            note("idle",buds_status(a))
        except Exception as e:errors.append("return "+str(e)[:93])
        os.write(fd,json.dumps([events,errors]).encode()+b"\n")
        os.close(fd)
