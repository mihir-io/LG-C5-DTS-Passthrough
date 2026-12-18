"""Paired local A/V controls, HDMI 1 through HDMI 2 back to HDMI 1."""
from core_peer import ssh,source,subprocess,check,sys,json,time,stamp
from cue_video import OUT
from switch_onn import sample,short
import threading,re

def program(mode):
    resident=mode.startswith("resident-")
    if resident:
        mode=mode[len("resident-"):]
        check(mode.startswith("dtshd-"),"resident movie")
    text=source("vlc_observe.py").split("def audio_log(")[0]+source("input_switch_tv.py")
    if mode=="probe":return text.split("def compare_inputs(")[0].replace('"getAppInfo","launch"','"getAppInfo"')+"\nmenu_check()\n"
    mat=re.fullmatch(r"mat-(stock|profile|loaded|isolated)-\d\d",mode)
    if mat:return text+'\ncompare_inputs("MAT",30,2,'+repr(mat[1])+')\n'
    if re.fullmatch("stock-silent-(auto|optical)-[0-9]{2}",mode):
        start=json.loads((OUT/"route-resident-before.json").read_text())
        p=text.split("def menu_check(")[0].replace('"getAppInfo","launch"','"getAppInfo"')
        return (p+source("setting_read.py")+source("setting_trip_tv.py")+
                '\nsound_trip('+repr(mode.split("-")[2])+',"NO_AUDIO",'+repr(start["menu"])+',5)\n')
    if re.fullmatch("stock-silent-other-[0-9]{2}",mode):
        return text+'\ncompare_inputs("NO_AUDIO",5,3)\n'
    if re.fullmatch("stock-(silent|pcm)-[0-9]{2}",mode):
        codec="PCM" if "-pcm-" in mode else "NO_AUDIO"
        return text+'\ncompare_inputs("'+codec+'",5)\n'
    route=re.fullmatch(r"(truehd|dtshd)-(auto|optical)-\d\d",mode)
    if route:
        start=json.loads((OUT/("route-resident-before.json" if resident else "route-initial.json")).read_text())
        check(start["prev_allowed"] and start["menu"]["prevSoundOutput"]=="tv_external_speaker"
              and start["menu"]["soundOutputDigital"]=="passThrough","menu baseline")
        source_type="MAT" if route[1]=="truehd" else "DTS_HD"
        p=text.split("def menu_check(")[0].replace('"getAppInfo","launch"','"getAppInfo"')
        return (p+source("setting_read.py")+source("setting_trip_tv.py")+
                "\nsound_trip("+repr(route[2])+","+repr(source_type)+","+repr(start["menu"])+
                (",22" if resident else "")+")\n")
    check(re.fullmatch(r"(truehd|dtshd)-\d\d",mode),"mode")
    codec="MAT" if mode.startswith("truehd") else "DTS_HD"
    return text+'\ncompare_inputs("'+codec+'"'+(',27' if resident else '')+')\n'

def execute(pipe,pin,mode):
    data=program(mode).encode("ascii")
    compile(data,"<input switch>","exec")
    if mode=="probe":
        subprocess.run(ssh(pipe,pin),input=data,timeout=18,check=True)
        return
    dest=OUT/("switch-"+mode+".json")
    check(not dest.exists(),"record exists")
    if mode.startswith("stock-"):
        from core_peer import status,BASE
        check(status()==BASE,"expected NHK on stock audio")
        t=stamp()
        r=json.loads(subprocess.check_output(ssh(pipe,pin),input=data,timeout=37))
        with dest.open("x") as f:
            json.dump(dict(mode=mode,utc=t,tv=r,finished=stamp()),f,indent=2)
        print(r["events"],r["errors"],r["rows"][-1:],r.get("driver_after"))
        check(not r["errors"] and r.get("final") and r.get("driver_after")==False,"stock switch")
        return
    mat=mode.startswith("mat-")
    if mat:
        from mat_activity import sample as read_source
    else:read_source=sample
    a=read_source()
    resident=mode.startswith("resident-")
    hd=resident or mode.startswith(("dtshd","mat-loaded-","mat-profile-"))
    check(a["plex"] and a["active"] and a["outputs"] and a["hdmi"]==("trial" if hd else "stock")
          and a["state"] in ("unknown","PLAYING"),"Plex not active on intended profile")
    if resident or mode.count("-")==2:
        check(a["outputs"][0][0]==("DTS_HD" if hd and not mat else "DOLBY_TRUEHD") and a["state"]=="PLAYING",
              "source codec")
    if mat:
        from core_peer import status
        check(a["active"]==1 and status()["formats"]==("5,6,7,8,14" if hd else "5,6,14"),"Onn settings")
    print("Plex preflight",short(a),flush=True)
    if mode.startswith("dtshd-optical-"):
        prefix=OUT/("dts-ma-"+mode[-2:])
        with prefix.with_suffix(".optical").open("x") as req:req.write(stamp())
        deadline=time.monotonic()+3.5
        ready=prefix.with_suffix(".ready")
        while not ready.exists() and time.monotonic()<deadline:time.sleep(.07)
        check(ready.exists() and 0<=time.time()-ready.stat().st_mtime<3,"optical response missing")
    result=dict(mode=mode,utc=stamp(),onn=[a],errors=[])
    done=threading.Event()
    def monitor():
        prev=short(a)
        was_away=False
        paused=0
        notified=False
        while not done.wait(.17):
            try:
                x=read_source()
                result["onn"].append(x)
                if mode.startswith("dtshd-") and mode.count("-")==2:
                    if x["hdmi"] in ("absent","different"):was_away=True
                    if (was_away and x["hdmi"]=="trial" and x["plex"] and x["state"]=="PAUSED"
                            and not x["active"] and not x["outputs"]):
                        paused+=1
                    else:paused=0
                    if paused>=3 and not notified:
                        ack=OUT/("dts-ma-"+mode[-2:]+".paused-"+mode.split("-")[1])
                        with ack.open("x") as f:f.write(x["utc"])
                        result["confirmed_pause"]=x["utc"]
                        notified=True
                if short(x)!=prev:
                    print("Onn",x["utc"],short(x),flush=True)
                    prev=short(x)
            except Exception as e:result["errors"].append(type(e).__name__)
    thread=threading.Thread(target=monitor,daemon=True)
    thread.start()
    try:
        p=subprocess.run(ssh(pipe,pin),input=data,stdout=subprocess.PIPE,timeout=74 if resident or mat else 49)
        p.check_returncode()
        result["tv"]=r=json.loads(p.stdout)
        print("C5 events",r["events"],"errors",r["errors"],flush=True)
        last=None
        for s in r["rows"]:
            state=s[1:5]+s[8:10]
            if state!=last:print("C5",round((s[0]-r["start"])/1e6,3),state,flush=True)
            last=state
        print("Returned",r.get("back"),"HDMI 1",r.get("final"),"driver",r.get("driver_after"),flush=True)
        if mat:print("Output",r["outputs"][-4:],"faults",r["faults"],"last",r["rows"][-1:],flush=True)
    finally:
        done.set()
        thread.join(7)
        result["finished"]=stamp()
        dest.write_text(json.dumps(result,indent=2)+"\n")

if __name__=="__main__":
    execute(*sys.argv[1:])
