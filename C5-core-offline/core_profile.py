"""TV-side temporary HDMI profile. The independent owner performs the
rollback on release, loss of its pipe, timeout or partial setup failure.
Uses the same volatile model key and two services as Stage 1D.
"""
def set_profile(target):
    require(target in BLOCKS,"profile value")
    request_audio("setConfigs","config",{"configs":{KEY:target}})
    require(profile()==target,"profile readback")
def refresh(service):
    require(service in SERVICES,"unexpected service")
    subprocess.run(["/usr/bin/timeout","15","/bin/systemctl","restart",service],
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,timeout=17,check=True)
def await_ready(fn,seconds):
    deadline=CLOCK()+seconds*1000000
    error="not ready"
    while CLOCK()<deadline:
        try:
            val=fn()
            if val:return val
        except Exception as e:error=str(e)[:90]
        time.sleep(.45)
    raise ValueError("wait "+error)
def apply_audio(target):
    current=profile()
    require(current in BLOCKS,"unexpected model value")
    if current!=target:set_profile(target)
    refresh(SERVICES[0])
    def advertised():
        return arc_template()[0]==BLOCKS[target] and receiver()
    await_ready(advertised,32)
    time.sleep(.7)
    require(advertised(),"proposal changed")
    refresh(SERVICES[1])
    def up():
        a=profile_snapshot(target)
        p=raw("/proc/lgtv-driver/hdmi_status/hdmi.p3").splitlines()
        require(b"link_hpd:1" in p and b"link_video_width:3840" in p,"video not ready")
        return a
    def stable():
        val=up()
        time.sleep(.8)
        return val if up()==val else None
    return await_ready(stable,14)

def profile_owner(baseline,rd,wr,live):
    t=CLOCK()
    v=dict(updated=False,restored=False)
    try:
        if live:
            require(profile()==ORIGINAL and audio_absent(),"baseline changed")
            expected=trial_db(baseline["db"])
            v["updated"]=True
            current=apply_audio(TRIAL)
            v["receiver_unchanged"]=current["connected"]==baseline["connected"]
            v["db_check"]=db_comparison(baseline["db"],expected,current["db"])
            v["model_key_only"]=all(k in ("unchanged","expected bytes","same JSON")
                                    for k in v["db_check"].values())
            require(v["receiver_unchanged"] and v["model_key_only"],
                    "unexpected capability or database change")
        else:current=profile_snapshot(ORIGINAL)
        v["ready_us"]=CLOCK()-t
        send_result(wr,dict(ready=True,temporary=current,ready_us=v["ready_us"]))
        left=min(54,98-(CLOCK()-t)/1e6) if live else 4
        require(left>=(51 if live and EXTENDED_CORE else 1),"no trial time")
        if live and globals().get("VLC_REPEAT",False):
            request=repeat_release(rd,left,False)
        else:request=os.read(rd,1) if select.select([rd],[],[],left)[0] else b""
        v["returned"]=request==b"R"
    except BaseException as e:v["error"]=type(e).__name__+" "+str(e)[:90]
    finally:
        try:
            v["rollback_us"]=CLOCK()-t
            if v["updated"]:
                # Do not trigger a format refresh during the independent
                # driver's bounded cleanup if its supervising client died.
                if not v.get("returned"):
                    time.sleep(4)
                try:await_ready(audio_absent,18)
                except Exception:
                    if profile()==TRIAL:set_profile(ORIGINAL)
                    raise
                try:final=apply_audio(ORIGINAL)
                except Exception as e:
                    v["first_restore_error"]=str(e)[:80]
                    require(profile() in BLOCKS and audio_absent(),"unexpected owner")
                    final=apply_audio(ORIGINAL)
            else:final=profile_snapshot(ORIGINAL)
            v["final"]=final
            v["restored"]=final==baseline
        except BaseException as e:v["restore_error"]=type(e).__name__+" "+str(e)[:90]
        v["total_us"]=CLOCK()-t
        try:send_result(wr,dict(profile_end=v))
        finally:os._exit(0)

def notify(tag,value):
    print(json.dumps([tag,value],separators=(",",":")),flush=True)

def take_port():
    require(select.select([0],[],[],14)[0],"source deadline")
    data=sys.stdin.buffer.readline(8)
    require(re.fullmatch(rb"\d{4,5}\n",data),"no player")
    return int(data)

def stock_proof(r):
    return bool(not r["active"] and r["baseline_back"] and r["attempted"]==[1,0] and
       r.get("trailer_ack") and r.get("source_released") and not r["errors"] and
       len([a for a in r["stream"] if a and a[1:3]==["DTS",48000] and a[4]==0 and
           a[8]==a[9]==1 and a[11]==a[15]==1])>=2)

def combined(driver,keys,live):
    for sig in (signal.SIGINT,signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    system_check()
    before=profile_snapshot(ORIGINAL)
    require(audio_absent() and os.access("/sbin/rmmod",os.X_OK),"missing prerequisite")
    trial_db(before["db"])
    recent=any(s.startswith("hdmi gate stock(returns 0) ") for s in audit_log())
    notify("diagnostic_present",recent)
    notify("before",before)
    a,b=os.pipe()
    c,d=os.pipe()
    pid=os.fork()
    if not pid:
        try:
            os.close(b)
            os.close(c)
            profile_owner(before,a,d,live)
        finally:os._exit(2)
    os.close(a)
    os.close(d)
    first=None
    try:
        first=receive_result(c,72)
        require(first.get("ready"),"profile setup")
        window=CLOCK()
        notify("profile",first)
        if live:
            port=take_port()
            s=run_peer(port,keys[0],None,True)
            notify("source",s)
            require(stock_proof(s),"stock DTS input unconfirmed")
            port=take_port()
            require(CLOCK()-window<(22000000 if EXTENDED_CORE else 26500000)
                    and profile_snapshot(TRIAL)==first["temporary"],
                    "preflight changed")
            r=run_peer(port,keys[1],driver,True)
            if EXTENDED_CORE and r.get("baseline_back"):
                try:r["output_log"]=audio_events()
                except Exception as e:r["log_error"]=str(e)[:100]
            notify("core",r)
    except BaseException as e:
        try:notify("reason",str(e)[:120])
        except OSError:pass
    finally:
        try:
            if first and first.get("ready"):os.write(b,b"R")
        except OSError:pass
        os.close(b)
        final=first if first and "profile_end" in first else receive_result(c,132)
        os.close(c)
        os.waitpid(pid,0)
        notify("end",final["profile_end"])
