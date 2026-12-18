"""Onn-side observations via the existing ADB connection. Do not install apps."""
import re,sys,time,json
from switch_onn import short
from core_peer import shell,stamp,check,BASE
from mat_activity import status,sample,nhk
from cue_video import OUT

def frames(target):
    check(target in ("plex","nhk"),"unexpected player")
    pkg="com.plexapp.android" if target=="plex" else "jp.or.nhk.nhkworld.tv"
    lines=shell("dumpsys SurfaceFlinger --list | grep -i 'SurfaceView.*"+pkg+"' || true")
    for name in lines.splitlines()[:5]:
        name=name.strip()
        if not ("(BLAST)" in name and re.fullmatch(r"[\w. \[\]()/{}:#_-]+",name)):continue
        data=shell("dumpsys SurfaceFlinger --latency '"+name+"'")
        stamps=[int(c[1]) for row in data.splitlines() if len(c:=row.split())==3
                and c[1].isdigit() and 0<int(c[1])<2**63-1]
        if stamps:return max(stamps)
    return 0

def moving(target):
    a=frames(target)
    time.sleep(.75)
    b=frames(target)
    return [a,b]

def save(name,rec):
    with (OUT/("mat-"+name+".json")).open("x") as f:
        json.dump(rec,f,indent=2)

def play(condition,tag):
    # Called only after visually checking the selected title and Resume button.
    expected="stock" if condition=="stock" else "trial"
    v=sample()
    check(v["plex"] and not v["active"] and v["state"]!="PLAYING" and v["hdmi"]==expected,"not on title page")
    check(not (OUT/("mat-play-"+tag+".json")).exists(),"existing play")
    shell("input keyevent KEYCODE_DPAD_CENTER")
    r=dict(when=stamp(),before=v,rows=[])
    time.sleep(3.7)
    for _ in range(13):
        x=sample()
        r["rows"].append(x)
        if x["active"] and x["outputs"]:break
        time.sleep(.45)
    if x["plex"] and x["state"]=="PLAYING":r["frames"]=moving("plex")
    print("Started",short(x),r.get("frames"))
    save("play-"+tag,r)
    check(x["state"]=="PLAYING" and x["plex"] and x["active"]==1 and x["hdmi"]==expected
          and len(x["outputs"])==1 and x["outputs"][0][0]=="DOLBY_TRUEHD","check current player")

def finish(condition,tag):
    v=sample()
    check(v["plex"],"Plex not in foreground")
    r=dict(when=stamp(),before=v,frames=moving("plex"),after=sample())
    print("End of observation",short(r["after"]),r["frames"],flush=True)
    check(r["after"]["plex"],"signal changed")
    if r["after"]["state"] in ("PLAYING","PAUSED","BUFFERING") or r["after"]["active"]:
        shell("input keyevent KEYCODE_BACK")
        time.sleep(1.3)
    x=sample()
    check(x["active"]==0 and x["state"]!="PLAYING","Plex still playing")
    if x["plex"]:
        shell("input keyevent KEYCODE_HOME")
        time.sleep(.85)
    r["idle"]=status()
    check(r["idle"]["app"]=="home" and r["idle"]["started"]==0,"not on home")
    if condition=="stock":
        r["nhk"]=nhk()
        print("NHK",r["nhk"])
    else:
        check(r["idle"]["formats"]=="5,6,7,8,14","session already closed")
        (OUT/("dts-mat"+tag+".stop")).touch(exist_ok=False)
        print("Requested restoration",tag,flush=True)
    save("end-"+tag,r)

def confirm(tag):
    s=status()
    if s["app"]=="home":s=nhk()
    check(s==BASE,"return to NHK")
    a,b=moving("nhk")
    r=dict(utc=stamp(),state=s,frames=[a,b],moving=0<a<b,onn=sample())
    print(r)
    check(r["moving"] and r["onn"]["active"]==1 and r["onn"]["hdmi"]=="stock","NHK inactive")
    save("nhk-"+tag,r)
if __name__=="__main__":
    cmd,tag=sys.argv[1:]
    check(re.fullmatch(r"(stock|profile|loaded)-\d\d",tag),"condition")
    condition=tag.split("-")[0]
    if cmd=="play":play(condition,tag)
    elif cmd=="finish":finish(condition,tag)
    elif cmd=="confirm":confirm(tag)
    else:raise ValueError("operation")
