"""TrueHD control with stock EDID and stock Android formats. No profile or service owner."""
import json,queue,re,sys,time
from core_peer import BASE,LINK,check,checked,source,ssh,stamp,start
from live_core import safe_input
from mat_activity import status
from vlc_dts import watch,send
from vlc_package import OUT,bundle,inspect

RUN=r"""
def original_profile(driver):
    for sig in (signal.SIGHUP,signal.SIGINT,signal.SIGTERM):signal.signal(sig,signal.SIG_IGN)
    before=preflight()
    notify("base",before)
    require(ack(b"H",12),"baseline declined")
    r=dict(errors=[],hold=[])
    try:
        require(profile_snapshot(ORIGINAL)==before["before"],"changed profile")
        r["base"]=driver.prepare(r)
        driver.enter(r["base"],r)
        repeat_listen(r,driver,None)
    except BaseException as e:r["errors"].append(str(e)[:100])
    finally:
        try:driver.finish(r)
        except BaseException as e:r["errors"].append(str(e)[:100])
        notify("core",r)
    notify("end",dict(absent=audio_absent(),same=profile_snapshot(ORIGINAL)==before["before"],row=read_state()))
"""

def program():
    # Keep the same driver owner, payload, deadlines, counters, log checks
    # and PCM checks. Exclude the entire HDMI profile writer and its renewal.
    text=bundle(True,True,True,True,True).decode("ascii")
    writer=source("core_profile.py").split("def notify(")[0]
    trial=source("vlc_run_tv.py")
    trial=trial[trial.index("def listen("):]
    for section in (writer,trial,'                os.write(profile_pipe,b"K")\n'):
        check(text.count(section)==1,"session layout")
        text=text.replace(section,"")
    text=text.replace("\nvlc_trial(VideoSession(",RUN+"\noriginal_profile(VideoSession(")
    check(text.count("systemctl")==text.count('["/bin/systemctl","is-active"]')==1 and
        all(k not in text for k in ("setConfigs","profile_owner","setSystemSettings",
        "amixer","/proc/aaudio","/dev/snd",'"launch"',"vlc_trial(")) and
        all(text.count(k)==1 for k in ("original_profile(VideoSession(",'os.write(driver.cmd,b"K")',
        "repeat_release(request,lifetime,True)",'["/sbin/rmmod","earc_route"]',"driver.enter(",
        "driver.finish(","repeat_listen(r,driver,None)")),"stock profile and driver scope")
    compile(text,"<isolated TrueHD>","exec")
    return text.encode("ascii")

def run(pipe,pin,tag):
    check(re.fullmatch(r"\d\d",tag),"tag")
    path=OUT/("dts-isolated-"+tag+".json")
    end=path.with_suffix(".stop")
    check(not path.exists() and not end.exists(),"existing run")
    ref=json.loads((OUT/"isolate-pre.json").read_text())
    inspect()
    check(checked(bundle(True,True,True,True,True))==ref["session"],"resident code changed")
    program_bytes=program()
    check(status()==BASE and safe_input()==LINK,"stock NHK required")
    item=dict(utc=stamp(),program=checked(program_bytes),errors=[],ticks=0)
    call=ssh(pipe,pin)
    call[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(program_bytes))+"))'"
    tv=start(call)
    q=queue.Queue()
    watch(q,"tv",tv)
    try:
        tv.stdin.write(program_bytes)
        tv.stdin.flush()
        expiry=time.monotonic()+310
        stopping=False
        last=0
        while time.monotonic()<expiry:
            check(item.get("active") or time.monotonic()<expiry-280,"driver setup timeout")
            if not stopping and (end.exists() or time.monotonic()>expiry-40):
                check(item.get("active"),"not active")
                send(tv,b"F")
                stopping=True
            try:k,v=q.get(timeout=.3)
            except queue.Empty:continue
            if k=="tv_done":break
            if k=="base":
                check(v["before"]==ref["before"] and v["absent"] and v["ram_clear"],"TV baseline changed")
                send(tv,b"H")
            elif k=="tick":
                if not stopping:
                    check(item.get("active") and v==item["ticks"]+1,"missing heartbeat")
                    last=time.monotonic()
                    send(tv,b"K")
                continue
            elif k=="renewed":
                check(0<time.monotonic()-last<2 and v==item["ticks"]+1,"late heartbeat")
                item["ticks"]=v
                continue
            elif k=="active":
                print("ORIGINAL PROFILE READY",stamp(),flush=True)
            elif k=="stop":
                if not stopping:send(tv,b"F")
                stopping=True
                item["errors"].append("health stop")
            elif k in ("route","format","audio_event"):
                if k=="route":print(v[:8],flush=True)
                continue
            elif k=="core":
                d=v.get("driver",{})
                print("C5",v["errors"],"removed",d.get("removed"),"restored",d.get("restored"),
                      "cleared",d.get("ram_clear"),flush=True)
            elif k=="end":
                print("Returned",v,flush=True)
            else:raise ValueError("unexpected message")
            item[k]=v
            if k=="end":break
    except Exception as exc:item["errors"].append(str(exc)[:100])
    finally:
        try:tv.stdin.close()
        except OSError:pass
        item["exit"]=tv.wait(timeout=84)
        while not q.empty():
            key,value=q.get()
            if key in ("core","end"):item[key]=value
        if tv.stderr.read():item["errors"].append("TV reported diagnostic errors")
        item["finished"]=stamp()
        with path.open("x") as f:json.dump(item,f,indent=2)
    check(item["exit"]==0 and not item["errors"] and item["core"]["source_done"]
          and item["end"]["absent"] and item["end"]["same"] and all(item["core"]["driver"][x]
          for x in ("requested","removed","restored","ram_clear")),"check driver removal")
    check(not item["core"]["errors"],"inspect audio state")

if __name__=="__main__":run(*sys.argv[1:])
