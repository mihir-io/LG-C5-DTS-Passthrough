"""Attended VLC run on this C5, with local recovery on each device."""
import threading,queue,sys,re,time,json,subprocess
from core_peer import status,BASE,IDLE,LINK,ADB,stamp,start,source,ssh,checked,check,shell,nhk
from live_core import safe_input,prepare,copy,clean,TRIAL_LINK
from vlc_dolby import focused,adb,endpoint
from vlc_package import bundle,assets,FILES,VIDEO,PIN,DEX,OUT
from vlc_package import sync_assets,SYNC_PIN,loop_assets,LOOP_PIN,MA_DEX,MA_FILES
from onn_ma import plex_idle

def on_device(stage,url,include_plex=False):
    check(re.fullmatch(r"/data/local/tmp/core\.[A-Za-z0-9]{8}",stage),"stage")
    if url in ("manual","ma"):
        cmd=source("vlc_onn.sh").split("timeout 3 am start")[0].replace("@STAGE@",stage)
        if url=="ma":
            cmd=cmd.replace("5,6,7,14","5,6,7,8,14").replace("CuePcm","CueMa")
            check(cmd.count("5,6,7,8,14")==3 and "CuePcm" not in cmd,"HD formatter")
        if include_plex:
            check(cmd.count("grep -q org.videolan.vlc")==1,"return handling")
            cmd=cmd.replace("grep -q org.videolan.vlc","grep -Eq 'org[.]videolan[.]vlc|com[.]plexapp[.]android'")
        return cmd+"""echo MANUAL
count=0
while read -r -t 11 command; do
  [ "$command" = MORE ] || break
  count=$((count+1))
  echo "CONTINUE $count"
done
"""
    check(re.fullmatch(r"http://127\.0\.0\.1:[0-9]{4,5}/[0-9a-f]{24}/DTS-(Core|Sync|Loop)\.mkv",url),"endpoint")
    return source("vlc_onn.sh").replace("@STAGE@",stage).replace("@CLIP@",url)

def send(proc,cmd):
    proc.stdin.write(cmd+b"\n")
    proc.stdin.flush()

def pump(events,kind,proc):
    check(kind in ("tv","player"),"unexpected reader")
    try:
        for raw in proc.stdout:
            if kind=="tv":events.put(json.loads(raw))
            else:events.put(("player",raw.decode("ascii","replace").strip()[:140]))
    finally:events.put((kind+"_done",None))

def watch(events,kind,proc):
    threading.Thread(target=pump,args=(events,kind,proc),daemon=True).start()

def player_watch(events,proc):
    watch(events,"player",proc)

def confirm_tail(tv,rec):
    lines=rec["player"]
    ok=(rec.get("player_exit")==0 and rec.get("active") is True
        and ("MANUAL" if rec.get("manual") else "PLAY") in lines and "PCM_RETURN_ERROR" not in lines
        and lines[-2:]==["PCM_OK return "+TRIAL_LINK,"RESTORED 5,6,14"])
    if ok:send(tv,b"F")
    return ok

def run(pipe,pin,tag,*,provider=None):
    check(re.fullmatch("(run|sync|loop|manual|ma|resident|matprofile|matloaded|eim)-[0-9][0-9]",tag),"run id")
    per_input=tag.startswith("eim-")
    mat=per_input or tag.startswith(("matprofile-","matloaded-"))
    if mat:
        from mat_activity import status as current_status,nhk as return_stream
    else:
        current_status,return_stream=status,nhk
    control=tag.startswith("matprofile-")
    resident=mat or tag.startswith("resident-")
    ma=resident or tag.startswith("ma-")
    files=MA_FILES if ma else FILES
    formats="5,6,7,8,14" if ma else "5,6,7,14"
    manual=ma or tag.startswith("manual-")
    repeat=manual or tag.startswith("loop-")
    audible=repeat or tag.startswith("sync-")
    dest=OUT/("dts-"+tag+".json")
    endfile=dest.with_suffix(".stop")
    check(not dest.exists() and not endfile.exists(),"existing run")
    optic=dest.with_suffix(".optical")
    granted=dest.with_suffix(".ready")
    if ma:check(not optic.exists() and not granted.exists(),"stale settings request")
    pauses=[dest.with_suffix(".paused-"+name) for name in ("auto","optical")] if ma and not resident else []
    check(not any(p.exists() for p in pauses),"existing pause")
    ref="resident-pre.json" if resident else "ma-pre.json" if ma else "manual-pre.json" if manual else "loop-pre.json" if repeat else ("sync-pre.json" if audible else "dts-pre.json")
    if mat:ref="isolate-pre.json" if int(tag[-2:])>=10 else "mat-pre.json"
    if per_input:
        from resident_port import prepared
        reference,prog=(provider or prepared)()
    else:reference=json.loads((OUT/ref).read_text())
    assets()
    if mat:
        MEDIA={}
        expect=None
    elif manual:
        if ma:
            from onn_ma import MEDIA
        else:
            from onn_clips import MEDIA
        check(reference["files"]==MEDIA,"local clips changed")
        expect=None
    else:
        buf=loop_assets() if repeat else (sync_assets() if audible else VIDEO.read_bytes())
        expect=LOOP_PIN if repeat else (SYNC_PIN if audible else PIN)
        if audible:check(reference.get("video")==expect,"audible preflight")
        check(checked(buf)==expect,"playback content changed")
    if control:
        from vlc_package import profile_control
        prog=profile_control()
    elif not per_input:prog=bundle(True,repeat,manual,ma,resident)
    allowed=(BASE,IDLE) if manual else (BASE,)
    def idle(state):
        return state==IDLE or (ma and plex_idle(state))
    def ready(state):
        return state in allowed or (ma and plex_idle(state))
    check(checked(prog)==reference["profile_session" if control else "session"] and ready(reference["onn"]) and reference["input"]==LINK,"preflight")
    rec=dict(utc=stamp(),session=checked(prog),ma=ma,video=expect,manual=manual,audible=audible,dex=MA_DEX if ma else DEX,requests=[],player=[],focus=[],errors=[])
    if mat:rec["condition"]="per-input" if per_input else "profile" if control else "loaded"
    call=ssh(pipe,pin)
    call[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(prog))+"))'"
    tv=start(call)
    events=queue.Queue()
    watch(events,"tv",tv)
    stage=server=port=player=t0=None
    home=sent=stop=started=False
    def error(e):
        rec["errors"].append(str(e).split("http://")[0][:110])
    try:
        check(ready(current_status()) and safe_input()==LINK,"Onn or HDMI changed")
        stage=prepare()
        copy(stage,files)
        if manual:
            cmd=on_device(stage,"ma" if ma else "manual",include_plex=per_input)
            rec["files"]=MEDIA
        else:
            clipname="DTS-Loop.mkv" if repeat else ("DTS-Sync.mkv" if audible else "DTS-Core.mkv")
            server,path=endpoint(buf,rec,clipname)
            port=adb("reverse","--no-rebind","tcp:0","tcp:"+str(server.server_port))
            check(port.isdigit() and 1023<int(port)<65536,"connection")
            cmd=on_device(stage,"http://127.0.0.1:"+port+path)
        tv.stdin.write(prog)
        tv.stdin.flush()
        deadline=time.monotonic()+(845 if repeat else 226)
        last_ack=0
        pending_at=None
        while manual or time.monotonic()<deadline:
            if repeat and not stop and (endfile.exists() or (mat and t0 and time.monotonic()-t0>(720 if per_input else 360))):
                rec["stop_requested"]=stamp()
                if not t0:raise ValueError("cancelled before playback")
                stop=True
                send(player,b"END")
                print("Stopping VLC",stamp(),flush=True)
            if ma and not resident and t0 and not stop and "optical_requested" not in rec and optic.exists():
                check(0<=time.time()-optic.stat().st_mtime<3,"stale optical request")
                rec["optical_requested"]=stamp()
                send(tv,b"O")
            if t0 and not stop:
                for p in pauses[:]:
                    if p.exists():
                        pauses.remove(p)
                        if 0<=time.time()-p.stat().st_mtime<2:
                            rec.setdefault("source_pauses",[]).append([p.suffix,stamp()])
                            send(tv,b"I")
            try:k,v=events.get(timeout=.32)
            except queue.Empty:
                if not manual and t0 and not stop and time.monotonic()-t0>=.9+len(rec["focus"])*1.15:
                    seconds=round(time.monotonic()-t0,2)
                    try:app=focused()
                    except Exception:app="unavailable"
                    rec["focus"].append([seconds,app])
                    if app=="vlc":started=True
                    if (started and app in ("NHK","home") and seconds>5) or (not rec["requests"] and seconds>9):
                        stop=True
                        if player.poll() is None:
                            try:send(player,b"END")
                            except OSError:pass
                continue
            if k=="tv_done":break
            if k=="optical_ready" and ma and not stop:
                check("optical_requested" in rec,"unexpected optical response")
                rec["optical_ready"]=v
                with granted.open("x") as f:f.write(stamp())
                print("Single optical transition authorized",stamp(),flush=True)
                continue
            if k=="player":
                rec["player"].append(v)
                if ma and v.startswith("DIRECT "):print(v,flush=True)
                if repeat and v.startswith("CONTINUE "):
                    last_ack=int(v.split()[1])
                    if manual and last_ack%14==0:
                        print("Manual control",last_ack,stamp(),flush=True)
                    elif not manual and (last_ack==3 or last_ack%12==0):
                        print("Loops running",round(time.monotonic()-t0,1),stamp(),flush=True)
                    continue
                if v=="READY":
                    check("PCM_OK lead "+TRIAL_LINK in rec["player"],"lead")
                    send(tv,b"P")
                    sent=True
                elif v=="MANUAL" and manual:
                    t0=time.monotonic()
                    rec["launch"]=stamp()
                    rec["settings"]=current_status()
                    check(rec["settings"]["formats"]==formats and safe_input()==TRIAL_LINK,"manual HDMI")
                    if per_input:
                        with dest.with_suffix(".active").open("x") as f:
                            json.dump(dict(utc=stamp(),profile=TRIAL_LINK,session=rec["session"]),f)
                    print("WATCH MANUAL READY",rec["settings"],stamp(),flush=True)
                elif v=="PLAY":
                    t0=time.monotonic()
                    rec["launch"]=stamp()
                    print("VLC started",rec["launch"],flush=True)
                continue
            if k=="player_done":
                stop=True
                rec["player_exit"]=player.wait(timeout=3)
                if rec["player_exit"]:
                    error("Onn exit "+str(rec["player_exit"]))
                    rec["onn_error"]=player.stderr.read().decode("ascii","replace").split("http://")[0][-340:]
                if sent and "active" in rec:
                    rec["confirmed_tail"]=confirm_tail(tv,rec)
                    if not rec["confirmed_tail"]:
                        error("Onn return unconfirmed")
                        tv.stdin.close()
                elif not sent:send(tv,b"X")
                print("Onn finished",rec["player"][-3:],"VLC requests",len(rec["requests"]),flush=True)
                continue
            if k=="tick" and repeat:
                if not stop:
                    check(t0 and v==last_ack+1 and player.poll() is None and
                          (manual or (time.monotonic()-t0<=612 and focused()=="vlc")),"VLC or control interrupted")
                    pending_at=time.monotonic()
                    send(tv,b"K")
                continue
            if k=="renewed" and repeat:
                if not stop:
                    check(pending_at and time.monotonic()-pending_at<2 and v==last_ack+1,
                          "stale TV confirmation")
                    pending_at=None
                    send(player,b"MORE")
                continue
            if k=="route" and resident:
                rec.setdefault("route_changes",[]).append(v)
                print("Route",v[:8],flush=True)
                continue
            if k=="edid_event" and per_input:
                rec.setdefault("edid_events",[]).append(v)
                print("EDID",v[0],v[1],v[2][0] if isinstance(v[2],list) else v[2],flush=True)
                continue
            if k=="format" and manual:
                rec.setdefault("formats",[]).append(v)
                print("HDMI input",v,flush=True)
                continue
            if ma and k=="audio_event":
                rec.setdefault("audio_events",[]).append(v)
                print(v,flush=True)
                continue
            rec[k]=v
            if k=="base":
                current=current_status()
                check(v["before"]==reference["before"] and ready(current),"state changed")
                check(not endfile.exists(),"cancelled")
                home=True
                if not manual or not idle(current):shell("input keyevent KEYCODE_HOME")
                time.sleep(.85)
                observe=current_status()
                if per_input:
                    # Home can retain a draining PCM track for a short time.
                    until=time.monotonic()+4.8
                    while not idle(observe) and observe["app"]=="home" and time.monotonic()<until:
                        time.sleep(.4)
                        observe=current_status()
                    rec["idle"]=observe
                check(idle(observe),"Onn not idle")
                send(tv,b"H")
                print("HDMI handshake",stamp(),flush=True)
            elif k=="profile":
                check(idle(current_status()) and safe_input()==TRIAL_LINK,"Onn did not receive the new HDMI capabilities")
                if per_input:print("HDMI 1 updated",stamp(),flush=True)
                if not manual:print("WATCH",stamp(),flush=True)
                player=start(ADB+["shell","-T",cmd])
                player_watch(events,player)
            elif k=="active":
                check(sent and player.poll() is None and not endfile.exists(),"source expired")
                send(player,b"GO")
            elif k=="stop":
                if provider and per_input:
                    dest.with_suffix(".fault").touch()
                    print("Ending the temporary session at C5 request",flush=True)
                if not stop and player and player.poll() is None:send(player,b"END")
                stop=True
            elif k=="core":
                for msg in v.get("errors",[]):error("C5 "+msg)
                if player and not stop and player.poll() is None:
                    try:send(player,b"END")
                    except OSError:pass
                d=v.get("driver",{})
                print("C5",v["errors"],"HDMI",sorted(set(x[1] for x in v.get("samples",[]))),
                      "DTS status",d.get("event5"),"removed",d.get("removed"),"returned",d.get("restored"),flush=True)
            elif k=="end":
                print("HDMI restored",v.get("restored"),v.get("restore_error"),flush=True)
                break
        else:error("TV deadline")
    except BaseException as e:error(e)
    finally:
        if per_input and dest.with_suffix(".active").exists():dest.with_suffix(".active").unlink()
        if player and player.poll() is None:
            try:
                if not stop:send(player,b"END")
                player.wait(timeout=14)
            except Exception as e:error(e)
        try:tv.stdin.close()
        except OSError:pass
        if home:
            try:
                if focused()=="vlc":
                    shell("input keyevent KEYCODE_BACK")
                    time.sleep(.6)
                    if focused()=="vlc":shell("input keyevent KEYCODE_HOME")
                key="encoded_surround_output_enabled_formats"
                if player and player.poll() is not None:
                    shell('if [ "$(settings get global '+key+')" = '+formats+' ]; then settings put global '+key+' 5,6,14; fi')
            except Exception as e:error(e)
        if server:
            try:
                if port and port.isdigit():
                    adb("reverse","--remove","tcp:"+port)
                    rec["reverse_removed"]=True
                server.shutdown()
                server.server_close()
            except Exception as e:error(e)
        if stage and (not player or player.poll() is not None):
            try:clean(stage,files);rec["clean"]=True
            except Exception as e:error(e)
        try:
            rec["tv_exit"]=tv.wait(timeout=160 if home else 6)
            while not events.empty():
                k,v=events.get()
                if k in ("base","core","reason","end"):rec[k]=v
            err=tv.stderr.read()
            if err:rec["tv_error"]=err.decode("ascii","replace")[-300:]
        except Exception as e:error(e)
        if home:
            try:
                rec["after"]=return_stream()
                if per_input:
                    time.sleep(1.7)
                    rec["after"]=current_status()
                rec["hdmi_back"]=safe_input()==LINK
            except Exception as e:error(e)
        rec["finished"]=stamp()
        dest.write_text(json.dumps(rec,indent=2)+"\n")
        print({k:v for k,v in rec.items() if k in ("errors","tv_exit","tv_error","onn_error","reason","after",
                         "hdmi_back","clean","reverse_removed","finished","player_exit")},flush=True)
        print("C5",rec.get("core",{}).get("errors"),"original HDMI",rec.get("end",{}).get("restored"),flush=True)
    check(not rec["errors"] and rec.get("confirmed_tail") and rec.get("core",{}).get("source_done")
          and ((rec["core"].get("absent") and "driver" not in rec["core"]) if control else
               (rec["core"]["driver"].get("restored") and rec["core"]["driver"].get("ram_clear")))
          and rec.get("tv_exit")==0 and not rec.get("tv_error") and rec.get("clean")
          and (manual or rec.get("reverse_removed")) and rec.get("hdmi_back") and rec.get("after")==BASE
          and rec.get("end",{}).get("restored"),"incomplete trial, inspect the recorded warnings")
if __name__=="__main__":run(*sys.argv[1:])
