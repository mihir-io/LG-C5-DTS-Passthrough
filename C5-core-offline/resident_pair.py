"""Run a preselected movie or the local core loop within an existing temporary session."""
from resident_port import LOG,OUT,source,json,check,prepared,TRIAL_LINK
from advert_read import base
from core_peer import ssh,sys,start,stamp,shell
from live_core import safe_input
from mat_activity import status,nhk
from mat_onn import moving
from vlc_dolby import focused,PKG
from vlc_dts import watch
from switch_onn import sample,short
import queue,re,time

FORMATS={"MAT":"DOLBY_TRUEHD","DTS":"DTS","DTS_HD":"DTS_HD"}
def body(codec,schedule):
    check(codec in FORMATS and schedule in ((3,2),(2,3),(2,),(3,)),"trial")
    plan,_=prepared()
    b=json.loads((LOG/(plan["snapshot"]+".json")).read_text())
    keep={k:b[k] for k in ("profile","services","cache","menu")}
    if plan.get("policy") in ("guarded","guarded-return","guarded-menu"):
        from resident_port import model_ref
        keep["profile"]=model_ref(b)
    text=base()+source("input_switch_tv.py")
    text+=source("advert_window_tv.py").split("def observe_for(")[0]
    text+=source("advert_movie_tv.py").split("def movie_rounds(")[0]
    text+='\nMODULE="/sys/module/earc_route"\n'+"def statnum("+source("core_session.py").split("def statnum(")[1].split("def check_active(")[0]
    text+="\nPORT=1\nREF=%r\nCODEC=%r\nSCHEDULE=%r\n"%(keep,codec,schedule)
    text+=source("resident_pair_tv.py")+"\ndo_rounds()\n"
    # Playback control and EIM updates are owned elsewhere.
    a=text.index("def service_update(")
    text=text[:a]+text[text.index("def dynamic_target(",a):]
    check(not any(k in text for k in ("updateEdid","setConfigs","setSystemSettings",'"restart"',"invoke_package","insmod")),"observer scope")
    compile(text,"<C5 switch>","exec")
    return text.encode("ascii")

def device_session(tag):
    check(re.fullmatch(r"eim-\d\d",tag),"trial label")
    path=OUT/("dts-"+tag+".active")
    check(path.exists() and not path.with_suffix(".stop").exists(),"no live session")
    rec=json.loads(path.read_text())
    check(rec["profile"]==TRIAL_LINK and rec["session"]==json.loads((LOG/"resident-plan.json").read_text())["session"],"different session")
    return rec

def play_data(codec):
    return sample(PKG if codec=="DTS" else "com.plexapp.android")

def playing(v,codec):
    return (v.get("vlc" if codec=="DTS" else "plex") and v["hdmi"]=="trial" and v["active"]>=1
          and len(v["outputs"])==1 and (v["outputs"][0][0]==FORMATS[codec] or
            (codec=="DTS" and v["outputs"][0]==["IEC61937","48000","0x00000003"])) and
          (v["state"] in ("unknown","PLAYING") if codec=="DTS" else v["state"]=="PLAYING"))

def home():
    if focused()=="vlc":
        shell("input keyevent KEYCODE_BACK")
        time.sleep(.6)
    elif "com.plexapp.android/" in shell("dumpsys window | grep mCurrentFocus="):
        v=sample()
        if v["state"] in ("PAUSED","PLAYING","BUFFERING") or v["outputs"]:
            shell("input keyevent KEYCODE_BACK")
            time.sleep(1.2)
    if focused()!="home":
        shell("input keyevent KEYCODE_HOME")
        time.sleep(1.2)

def return_nhk():
    if focused()!="NHK" or not status()["started"]:
        home()
        nhk()
    time.sleep(1.65)
    s=status()
    frames=moving("nhk")
    if s["app"]=="NHK" and (not s["started"] or frames[1]<=frames[0]):
        home()
        nhk()
        time.sleep(1.7)
        s=status()
        frames=moving("nhk")
    return dict(state=s,frames=frames,observation=sample(),link=safe_input(),utc=stamp())

def check_live(codec,seconds):
    until=time.monotonic()+seconds
    while True:
        v=play_data(codec)
        if playing(v,codec):return v
        if time.monotonic()>until:raise ValueError("player did not lock "+str(short(v)))
        time.sleep(.34)

def report(t):
    back=next((at for at,k,n in t["events"] if k=="request" and n==1),None)
    events=[]
    if back:
        for ts,line in t["outputs"]:
            if ts>=back and ("accepted" in line or "_cb_output_status" in line):
                events.append([round((ts-back)/1e6,3),line.split("ARC ")[-1][-66:]])
    print("HDMI",t["destination"],"return",events,"final",t["rows"][-1:],"errors",t["errors"],t["faults"],flush=True)

def run(pipe,pin,tag,codec,ports,serial,fixture=None):
    schedule=tuple(map(int,ports))
    check(re.fullmatch(r"\d\d",serial),"trial")
    dest=LOG/(tag+"-"+codec+"-"+serial+".json")
    check(not dest.exists(),"record exists")
    r=dict(utc=stamp(),session=device_session(tag),errors=[],codec=codec,plan=schedule,rounds=[])
    data=body(codec,schedule)
    command=ssh(pipe,pin)
    command[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read("+str(len(data))+"))'"
    tv=start(command)
    q=queue.Queue()
    watch(q,"tv",tv)
    try:
        tv.stdin.write(data)
        tv.stdin.flush()
        k,v=q.get(timeout=12)
        check(k=="start","TV session missing")
        r["start"]=v
        check(status()["formats"]=="5,6,7,8,14" and safe_input()==TRIAL_LINK,"source state")
        if codec=="DTS":
            check(focused() in ("NHK","home"),"Onn foreground")
            from resident_local import verify
            path=verify(fixture or tag)
            home()
            r["local_fixture"]=path.split("/")[-1]
            reply=shell("am start -a android.intent.action.VIEW -t video/x-matroska -p "+PKG+
                        " -d file://"+path)
            check("Error" not in reply,"VLC")
        else:
            v=sample()
            check(v["plex"] and not v["outputs"] and v["state"]!="PLAYING","verified Resume button required")
            shell("input keyevent KEYCODE_DPAD_CENTER")
        time.sleep(3.0)
        v=check_live(codec,20)
        print("Source",short(v),flush=True)
        if codec!="DTS":r["frames"]=moving("plex")
        time.sleep(1.65)
        for number in schedule:
            device_session(tag)
            s=dict(utc=stamp(),onn=[check_live(codec,7)],errors=[])
            r["rounds"].append(s)
            tv.stdin.write(b"P")
            tv.stdin.flush()
            end=time.monotonic()+58
            while time.monotonic()<end and q.empty():
                try:s["onn"].append(play_data(codec))
                except Exception as ex:s["errors"].append(type(ex).__name__)
                time.sleep(.19)
            k,t=q.get(timeout=5)
            check(k=="round","C5 comparison stopped")
            s["tv"]=t
            s["finished"]=stamp()
            report(t)
            check(t["destination"]==number and not t["faults"] and not t["errors"] and t["final"]
                and t["driver_after"] and t["monitor"][-1][2]=="1" and
                all(x[1]==codec and x[4]=="1" and x[7:10]==["0","On","0"] for x in t["rows"][-4:]),
                "check return before proceeding")
        check(q.get(timeout=4)[0]=="finished","comparison exit")
        if codec!="DTS":r["end_frames"]=moving("plex")
    except Exception as e:r["errors"].append(str(e)[:176])
    finally:
        try:tv.stdin.close()
        except Exception:pass
        try:
            r["exit"]=tv.wait(timeout=55)
            err=tv.stderr.read().decode("ascii","replace")
            if err:r["errors"].append(err[-230:])
        except Exception as ex:r["errors"].append(str(ex)[:110])
        try:home()
        except Exception as ex:r["errors"].append(str(ex)[:110])
        try:r["nhk"]=return_nhk()
        except Exception as ex:r["errors"].append(str(ex)[:110])
        r["finished"]=stamp()
        with dest.open("x") as f:json.dump(r,f,indent=2)
        print(r["errors"],r.get("nhk"),flush=True)
if __name__=="__main__":run(*sys.argv[1:])
