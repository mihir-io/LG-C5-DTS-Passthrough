"""Verify the paired HDMI 1 to HDMI 2 to HDMI 1 recordings offline."""
import json,re
from datetime import datetime
from pathlib import Path
HERE=Path(__file__).resolve().parent

def check(value,why):
    if not value:raise ValueError(why)

def compare(run,android,source,profile,hd):
    tv=run["tv"]
    samples=tv["rows"]
    check(not run["errors"] and not tv["errors"] and tv["source"]==source and
          tv["back"] and tv["final"] and tv["driver_after"]==hd,"input or collector")
    req=[e for e in tv["events"] if e[1]=="request"]
    check([e[2] for e in req]==[2,1] and
          [e[2] for e in tv["events"] if e[1]=="launched"]==[True,True],"selection")
    leave,back=[e[0] for e in req]
    check(abs(back-leave-5000000)<100000,"dwell")
    front=[(e[0],e[2]) for e in tv["events"] if e[1]=="foreground"]
    check(front[0][1]==front[-1][1]=="com.webos.app.hdmi1" and
          any(leave<t<back and f=="com.webos.app.hdmi2" for t,f in front),"foreground")
    def signal(s):
        return s[1:5]==[source,"192000","HDMI_PORT3","1"]
    check(len(samples)>70 and all(s[8:10]==["On","0"] for s in samples),"eARC/mute")
    check(all(signal(s) for s in samples if s[0]<leave) and
          any(leave<s[0]<back and s[1]=="NO_AUDIO" and s[4]=="0" for s in samples),"switch loss")
    after=[s for s in samples if s[0]>=back]
    first=next(i for i,s in enumerate(after) if signal(s))
    check(first>0 and after[first-1][1]=="NO_AUDIO" and all(signal(s) for s in after[first:]) and
          after[-1][0]-after[first][0]>10000000,"stable stream after return")
    onn=run["onn"]
    # MediaSession position is a reported anchor, not a frame counter. Keep
    # it visible separately from the actual output and elapsed sampling time.
    stamps=[datetime.fromisoformat(v["utc"]).timestamp() for v in onn]
    check(stamps[-1]-stamps[0]>18 and all(0<b-a<2 for a,b in zip(stamps,stamps[1:])),
          "Onn sampling coverage")
    check(len(onn)>15 and all(v["plex"] and v["active"]==1 and v["hdmi"]==profile and
          v["state"]=="PLAYING" and len(v["outputs"])==1 and
          v["outputs"][0][:2]==[android,"48000"] for v in onn),"Plex audio output")
    print("Plex position field delta ms",onn[-1]["position"]-onn[0]["position"])
    print(source,"Onn observations",len(onn),"TV observations",len(samples),
          "dwell ms",(back-leave)/1000,"last absence / first presence ms",
          (after[first-1][0]-back)/1000,(after[first][0]-back)/1000)
    return leave,back,tv["end"]

def verify(e):
    compare(e["truehd"],"DOLBY_TRUEHD","MAT","stock",False)
    left,back,end=compare(e["dtshd"],"DTS_HD","DTS_HD","trial",True)
    r=e["session"]
    c=r["core"]
    d=c["driver"]
    check(r["active"] and not r["errors"] and not c["errors"] and r["ma"] and
          r["settings"]["formats"]=="5,6,7,8,14" and r["session"]==e["pre"]["session"]
          and r["profile"]["temporary"]["config"]=="TrueHD+dts","driver window")
    phases=[x for x in c["source_state"]["transitions"] if left<=x[0]<=end]
    check([x[1] for x in phases]==["suspended","resumed"] and phases[0][0]<back<=phases[1][0] and
          phases[1][3]=="DTS_HD" and 0<phases[1][4]<20000000,"supervisor handover")
    def times(frag):
        return [round(float(re.search(r"^\[\s*(\d+\.\d+)",s)[1])*1e6)
                for s in r["audio_events"] if frag in s]
    accepted=times("hd status codec=7 output-type=3 matched=1 adec0-codec=0 started=0 adec1-codec=51 started=1 decoder=1: accepted")
    out=times("eARC Output Format : 1, 192000")
    check(any(t<left for t in accepted) and any(t<left for t in out)
          and any(back<t<u<end for t in accepted for u in out),"HD status and eARC selection")
    print("DTS-HD post-return decoder acceptance / eARC selection ms",
          (min(t for t in accepted if t>back)-back)/1000,(min(t for t in out if t>back)-back)/1000)
    b=e["post"]
    check(d["removed"] and d["restored"] and d["ram_clear"] and d["unloaded"] and d["requested"]
          and c["source_done"] and r["confirmed_tail"] and r["tv_exit"]==r["player_exit"]==0
          and not r.get("tv_error") and r["clean"] and r["hdmi_back"],"session return")
    check(e["initial"]["before"]==e["pre"]["before"]==r["base"]["before"]==r["end"]["final"]==b["before"]
          and r["end"]["restored"] and r["end"]["returned"] and e["initial"]["flags"]==d["flags"]==
          d["flags_after"]==b["flags"] and b["absent"] and b["ram_clear"] and b["identical"] and
          e["initial"]["input"]==b["input"] and r["finished"]<b["utc"],"post comparison")
    check(len(b["pcm"])==3 and len({s["underflow"] for s in b["pcm"]})==1 and
          all(s["row"][1:12]==["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]
              for s in b["pcm"]),"post PCM")
    n=e["nhk"]
    check(n["nhk_in_foreground"] and n["moving"] and n["active_tracks"]==1 and
          0<n["last_frame_ns"][0]<n["last_frame_ns"][1] and
          b["onn"]==r["after"]==dict(app="NHK",started=1,mode="3",formats="5,6,14"),"NHK")
    print("Stock HDMI, driver removal, PCM and NHK verified. Listener reports",e["listener"])

if __name__=="__main__":
    verify(json.loads((HERE/"input-switch-live.json").read_text()))
