"""Offline verification of the paired C5 digital output and Optical tests."""
from pathlib import Path
import json,re
HERE=Path(__file__).resolve().parent

def require(ok,description):
    if not ok:raise ValueError(description)

def playing(x,codec):
    return (x["plex"] and x["state"]=="PLAYING" and x["active"]==1 and
            len(x["outputs"])==1 and x["outputs"][0][:2]==[codec,"48000"])

def check_pair(data,key,baseline):
    d=data[key]
    tv=d["tv"]
    hd=key.startswith("dtshd")
    path=key.split("-")[1]
    target,normal=(("external_optical","external_arc") if path=="optical" else ("auto","passThrough"))
    carrier="DTS_HD" if hd else "MAT"
    profile="trial" if hd else "stock"
    require(not d["errors"] and not tv["errors"] and tv["back"] and tv["final"] and
        tv["driver_after"]==hd and tv["before"]==tv["after"]==baseline,key+" state")
    events=tv["events"]
    start,=[t for t,k,v in events if k=="request" and v==target]
    back,=[t for t,k,v in events if k=="return" and v==normal]
    require(4.9e6<back-start<5.4e6 and any(k=="target" and v[0]==target for t,k,v in events)
        and all(v for t,k,v in events if k in ("reply","return_reply","history")),key+" setting")
    rows=tv["rows"]
    require(len(rows)>=90 and rows[0][1:5]==[carrier,"192000","HDMI_PORT3","1"] and
            rows[-1][8:10]==["On","0"] and rows[-1][0]-back>15e6,key+" TV observation")
    if path=="optical":
        require(any(s[8:10]==["Off","1"] for s in rows if start<s[0]<back),key+" optical")
        require(any(k=="history_check" and v==[normal,baseline["prevSoundOutput"]] for t,k,v in events),
                "output history")
        delay=next(s[0]-back for s in rows if s[0]>back and s[8:10]==["On","0"])
        print(key,"eARC first seen back, ms",delay/1000)
    else:require(all(r[8:10]==["On","0"] for r in rows),key+" eARC lost")
    src=d["onn"]
    require(playing(src[0],"DTS_HD" if hd else "DOLBY_TRUEHD") and src[0]["hdmi"]==profile,key+" source")
    require(any(x["hdmi"]=="absent" for x in src) and any(x["hdmi"]=="different" for x in src),
            key+" HDMI interruption")
    require(all(x["state"]=="PAUSED" and x["plex"] and x["hdmi"]==profile and x["active"]==0
            and not x["outputs"] for x in src[-3:]),key+" delayed pause")
    require(not any(s[1]==carrier and s[4]=="1" for s in rows if s[0]>back),key+" resumed before Play")
    print(key,len(rows),"TV samples,",len(src),"Onn samples. Paused after settings returned.")
    return start,back

def verify(data):
    baseline=data["initial"]["menu"]
    require(baseline["eArcSupport"]=="on" and baseline["soundOutput"]=="external_arc" and
            baseline["soundOutputDigital"]=="passThrough","menu")
    for phase in ("truehd_return","first_return","after_optical","final"):
        s=data[phase]
        require(s["menu"]==baseline and s["driver"]==(phase=="after_optical") and
                s["state"][8:10]==["On","0"],"menu comparison "+phase)
    timing={k:check_pair(data,k,baseline) for k in ("truehd-auto","truehd-optical","dtshd-auto","dtshd-optical")}
    require(playing(data["truehd_auto_play_observation"]["after"],"DOLBY_TRUEHD") and
            playing(data["truehd_optical_play"]["samples"][-1],"DOLBY_TRUEHD"),"TrueHD after Play")
    r=data["session"]
    events=r["audio_events"]
    def times(expr):
        return [round(float(re.match(r"^\[\s*(\d+\.\d+)",s)[1])*1e6) for s in events if expr in s]
    accepts=times("hd status codec=7 output-type=3 matched=1 adec0-codec=0 started=0 adec1-codec=51 started=1 decoder=1: accepted")
    outputs=times("eARC Output Format : 1, 192000")
    a,b=timing["dtshd-auto"]
    c,d=timing["dtshd-optical"]
    for low,high in [(0,a),(b,c),(d,r["core"]["driver"]["stopped_us"])]:
        require(any(low<x<y<high for x in accepts for y in outputs),"DTS-HD admission and eARC")
    for path in ("auto","optical"):
        p=data[path+"_observations"]
        for phase,play in (("returned",False),("play",True)):
            snap=p[phase]
            require(snap["start"] and snap["start"][0]>0 and snap["end"] and
                    any(0<x<y for x,y in zip(snap["start"],snap["end"]))==play and
                    snap["frames_advance"]==play,path+" video frames")
            require(all(x["plex"] and x["state"]==("PLAYING" if play else "PAUSED") and
                        x["hdmi"]=="trial" and not x["outputs"] and x["active"]==0
                        for x in (snap["before"],snap["after"])),path+" after "+phase)
        require(p["returned"]["after"]["utc"]<p["play_command"]["play"]<p["play"]["before"]["utc"]<
            p["reopen"]["utc"] and playing(p["reopen"]["samples"][-1],"DTS_HD"),path+" reopen")
        print(path,"DTS-HD. Play resumed video alone. Reopening restored direct audio.")
    opt=r["core"]["optical"]
    require(opt["armed"]<c<opt["left"]<d<opt["returning"]<opt["done"] and
        opt["done"]-opt["left"]<16000000,"optical supervision")
    require(data["first_auto_session"]["errors"]==["C5 source return timed out"] and
            not r["errors"] and not r["core"]["errors"],"supervisor outcomes")
    std=data["stock"]["before"]
    for x,pre in [(data["first_auto_session"],data["first_pre"]),(r,data["pre"])]:
        drv=x["core"]["driver"]
        require(x["session"]==pre["session"] and x["clean"] and x["confirmed_tail"] and
                drv["removed"] and drv["restored"] and drv["ram_clear"] and drv["unloaded"] and
                x["player_exit"]==x["tv_exit"]==0 and x["hdmi_back"] and x["end"]["restored"] and
                x["end"]["final"]==x["base"]["before"]==pre["before"]==std and
                drv["flags"]==drv["flags_after"]==data["stock"]["flags"],"cleanup")
    post=data["post"]
    require(std==post["before"] and post["absent"] and post["ram_clear"] and post["identical"]
            and post["flags"]==data["stock"]["flags"] and post["input"]==data["stock"]["input"]
            and r["finished"]<post["utc"] and len(post["pcm"])==3 and all(p["row"][1:12]==
            ["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"] for p in post["pcm"]),
            "stock C5")
    n=data["nhk"]
    require(n["moving"] and n["nhk_in_foreground"] and n["active_tracks"]==1 and
            post["onn"]==r["after"]==dict(app="NHK",started=1,mode="3",formats="5,6,14"),"Onn and NHK")
    print("Confirmed stock profile, sound options, audio driver removal and NHK.")
if __name__=="__main__":
    verify(json.loads((HERE/"sound-recovery-live.json").read_text()))
