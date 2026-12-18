"""Exercise verified sync videos during the already running TV session."""
import time,sys,json,re
from vlc_dolby import focused,endpoint,adb,PKG
from vlc_package import OUT,sync_assets,SYNC_PIN
from onn_clips import DOLBY_PIN
from core_peer import checked,check,shell,stamp,status,LINK,IDLE,BASE,nhk
from live_core import safe_input,TRIAL_LINK

def clip(name,tag):
    check(name in ("core","dolby","stock") and re.fullmatch("[a-z0-9-]{2,16}",tag),"clip name")
    dest=OUT/("resident-"+tag+"-"+name+".json")
    check(not dest.exists(),"existing playback")
    core=name=="core"
    buf=sync_assets() if core else (OUT/"C5-Dolby-Digital-Sync.mkv").read_bytes()
    pin=SYNC_PIN if core else DOLBY_PIN
    check(checked(buf)==pin,"clip changed")
    if name=="stock":
        check(status()==IDLE and safe_input()==LINK,"stock source")
    else:
        check(status()==dict(app="home",started=0,mode="3",formats="5,6,7,8,14") and
              safe_input()==TRIAL_LINK,"source not idle on DTS profile")
    rec=dict(name=name,sha256=pin,requests=[],focus=[])
    server,path=endpoint(buf,rec,"DTS-Sync.mkv" if core else "Dolby-Digital.mkv")
    port=None
    try:
        port=adb("reverse","--no-rebind","tcp:0","tcp:"+str(server.server_port))
        check(port.isdigit() and 1023<int(port)<65536,"temporary endpoint")
        rec["launch"]=stamp()
        reply=shell("am start -a android.intent.action.VIEW -t video/x-matroska -p "+PKG+
                    " -d http://127.0.0.1:"+port+path)
        check("Error" not in reply,"VLC")
        t=time.monotonic()
        while time.monotonic()-t<23:
            time.sleep(.88)
            app=focused()
            rec["focus"].append([round(time.monotonic()-t,2),app])
            if time.monotonic()-t>5 and app=="home":break
            if time.monotonic()-t>10 and not rec["requests"]:break
    finally:
        try:
            if focused()=="vlc":
                shell("input keyevent KEYCODE_BACK")
                time.sleep(.55)
                if focused()=="vlc":shell("input keyevent KEYCODE_HOME")
        finally:
            server.shutdown()
            server.server_close()
            if port and port.isdigit():
                adb("reverse","--remove","tcp:"+port)
                rec["removed"]=True
        time.sleep(.9)
        rec["after"]=status()
        rec["end"]=stamp()
        with dest.open("x") as f:json.dump(rec,f,indent=2)
        print(name,rec["launch"],len(rec["requests"]),"requests",rec["focus"][-1:],rec["after"],flush=True)
    check(rec["removed"] and rec["requests"] and rec["after"]["app"]=="home" and
          rec["after"]["started"]==0,"playback handoff")
if __name__=="__main__":
    tag=sys.argv[1]
    for name in sys.argv[2:]:
        if name=="stock":
            check(status()==BASE and safe_input()==LINK,"stock audio")
            shell("input keyevent KEYCODE_HOME")
            try:
                time.sleep(1.2)
                clip(name,tag)
            finally:
                print(nhk())
        else:clip(name,tag)
