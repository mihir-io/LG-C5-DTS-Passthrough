"""TV-side CEC check. Restore a webOS speaker fallback only with matching routing history."""
def read_cec():
    keys=["simplinkEnable","simplinkAutoPowerOn"]
    reply=sound_call("getSystemSettings",{"category":"other","keys":keys})
    require(reply.get("returnValue") and all(reply["settings"].get(k) in ("on","off") for k in keys),"CEC read")
    return [reply["settings"][k] for k in keys]

def cec_write(value):
    require(value in ("off","on"),"CEC choice")
    return sound_luna("setSystemSettings",{"category":"other","settings":{"simplinkEnable":value}}).get("returnValue") is True

def option_child(fd,old):
    events=[]
    errors=[]
    def note(k,v):
        events.append([CLOCK(),k,v])
    try:
        choices_cec=sound_call("getSystemSettingValues",{"category":"other","key":"simplinkEnable"})
        enabled={v["value"] for v in choices_cec["values"]["arrayExt"] if v.get("active")}
        require(enabled=={"on","off"} and read_cec()==["on","on"] and old==option_values()
              and foreground()==LG3 and old["prevSoundOutput"]=="tv_external_speaker","CEC preflight")
        t=CLOCK()
        note("request","off")
        note("reply",cec_write("off"))
        time.sleep(1)
        note("off",read_cec())
        note("target",option_values())
        require(events[-2][-1][0]=="off","CEC off not confirmed")
        time.sleep(max(0,(t+5000000-CLOCK())/1e6))
    except Exception as e:errors.append(str(e)[:96])
    finally:
        for i in range(4):
            try:
                if read_cec()[0]=="on":break
                note("return","on")
                note("return_reply",cec_write("on"))
            except Exception as e:note("retry",str(e)[:54])
            time.sleep(.7)
        try:
            time.sleep(1.2)
            require(read_cec()[0]=="on","CEC not restored")
            m=option_values()
            note("after_cec",m)
            if (m["soundOutput"]=="tv_speaker" and m["prevSoundOutput"]=="external_arc"
                 and foreground()==LG3 and m["eArcSupport"]==old["eArcSupport"]):
                note("arc",option_set("soundOutput","external_arc"))
                time.sleep(1.1)
            m=option_values()
            if (m["soundOutput"]=="external_arc" and m["prevSoundOutput"] in ("tv_speaker","external_arc")
                    and old["prevSoundOutput"]=="tv_external_speaker"):
                note("history",option_set("prevSoundOutput",old["prevSoundOutput"]))
                time.sleep(.65)
            note("restored_cec",read_cec())
            note("settled",option_values())
            require(events[-2][-1]==["on","on"] and events[-1][-1]==old,"CEC or output restore")
        except Exception as e:errors.append(str(e)[:92])
        os.write(fd,json.dumps([events,errors]).encode()+b"\n")
        os.close(fd)
