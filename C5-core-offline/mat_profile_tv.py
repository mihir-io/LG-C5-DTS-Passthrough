"""Profile-only control for TrueHD. No driver is supplied or loaded.
The independent owner restores the HDMI profile on supervisor loss.
"""
VLC_MANUAL=True
VLC_REPEAT=True
EXTENDED_CORE=True

def clip(driver,window,temporary,profile_pipe):
    r=dict(samples=[],errors=[],absent=True,renewals=0)
    try:
        require(driver is None and ack(b"P",13),"source not ready")
        require(profile_snapshot(TRIAL)==temporary and audio_absent(),"profile changed")
        r["base"]=preview()["samples"]
        require(CLOCK()-window<12500000,"late start")
        tracker=observe_without_driver(r,window)
        notify("active",True)
        last=CLOCK()
        end=last+23000000
        pending=False
        last_format=None
        while CLOCK()<end:
            ready=select.select([0],[],[],resident_poll(tracker,CLOCK()))[0]
            if ready:
                msg=sys.stdin.buffer.readline(4)
                if msg==b"F\n":
                    r["source_done"]=True
                    break
                require(msg==b"K\n" and pending and CLOCK()-last<4500000,"source expired")
            row=read_state()
            r["absent"]=audio_absent()
            require(r["absent"] and row[8:10]==["On","0"],"driver, eARC or mute change")
            require(row[3]=="HDMI_PORT3" or (row[4]=="0" and row[1] in ("NO_AUDIO","UNKNOWN","DEFAULT")),"different active source")
            r["samples"].append(row)
            resident_sample(r,tracker,row,None)
            if row[1]!=last_format:
                notify("format",row[:3])
                last_format=row[1]
            if ready:
                os.write(profile_pipe,b"K")
                r["renewals"]+=1
                end=CLOCK()+23000000
                pending=False
                notify("renewed",r["renewals"])
            audio_events(r["resident"])
            if not pending and CLOCK()-last>=3000000:
                last=CLOCK()
                pending=True
                notify("tick",r["renewals"]+1)
        require(r.get("source_done") is True,"unconfirmed source return")
        r["return_pcm"]=preview()["samples"]
    except BaseException as exc:
        r["errors"].append(str(exc)[:90])
        if not r.get("source_done"):
            notify("stop",True)
            r["source_done"]=ack(b"F",10)
    return r
