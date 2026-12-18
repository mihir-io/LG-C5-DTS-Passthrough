"""Recheck the HD file and retained manual session evidence offline."""
from collections import Counter
from pathlib import Path
import json,hashlib
from datetime import datetime
HERE=Path(__file__).resolve().parent

def require(flag,msg):
    if not flag:raise ValueError(msg)

def verify_media(ev):
    m=ev["media"]
    file=(HERE/"Test videos"/m["name"]).read_bytes()
    require(hashlib.sha256(file).hexdigest()==m["sha256"]==ev["copy"]["sha256"],"MA video copy")
    require(m["audio"]["profile"]=="DTS-HD MA" and m["audio"]["sample_rate"]=="48000"
            and m["samples_per_channel"]==768000 and m["audio"]["channels"]==6 and
            m["lossless_pcm_sha256"]==m["source_pcm_sha256"]!=m["core_pcm_sha256"],"lossless data")
    require(m["packet_count"]==m["hbr_bursts"]==ev["wire192"]["verified_payloads"]==1500
            and ev["wire192"]["input_hash"]==m["raw_sha256"] and
            m["flash_frames"]==list(range(420,1051,90)) and max(map(abs,m["first_onset_ms"]))<1,
            "HD packaging or timing")
    c=ev["comparison"]
    other=(HERE/"Test videos"/c["name"]).read_bytes()
    require(hashlib.sha256(other).hexdigest()==c["sha256"]==ev["copy24"]["sha256"],
            "24-bit MA video copy")
    require(c["audio"]["profile"]=="DTS-HD MA" and c["audio"]["channels"]==6 and
            c["audio"]["bits_per_raw_sample"]=="24" and m["audio"]["bits_per_raw_sample"]=="16"
            and c["audio"]["sample_rate"]=="48000" and c["source_pcm_sha256"]==c["lossless_pcm_sha256"]
            and c["packet_count"]==1500 and c["checked_rates"]==[192000,768000] and
            c["flash_frames"]==m["flash_frames"] and len(c["onset_ms"])==len(m["first_onset_ms"])==8
            and max(map(abs,c["onset_ms"]))<1,"24-bit fixture")
    for key,data in [("copy",m),("copy24",c)]:
        require(ev[key]["file"]=="/storage/emulated/0/Movies/C5-Sync/"+data["name"] and
                "duration=22000" in ev[key]["index"],"Android media entry")

def verify_interruption(stage,reason):
    """An aborted run must leave a separately verified stock device."""
    a,r,b=stage["before"],stage["trial"],stage["restored"]
    x=r["core"]
    d=x["driver"]
    require(r["manual"] and r["ma"] and r["session"]==a["session"] and r["active"] and
            r["settings"]["formats"]=="5,6,7,8,14" and r["profile"]["temporary"]["config"]=="TrueHD+dts",
            "unexpected trial setup")
    require(reason in x["errors"] and "C5 "+reason in r["errors"] and r["stop"]
            and "stop_requested" not in r,"unrecorded stop")
    if reason=="source changed":
        require(any(s[3]=="HDMI_PORT2" for s in x["samples"][-5:]),"source switch")
    else:
        require(any(s[9]=="1" for s in x["samples"][-5:]) and
                any(s[8]=="Off" for s in x["samples"][-5:]) and
                "PCM_RETURN_ERROR" in r["player"] and not r["confirmed_tail"],"eARC interruption")
    require(r["clean"] and r["player_exit"]==r["tv_exit"]==0 and not r.get("tv_error")
            and d["unloaded"] and d["removed"] and d["restored"] and d["ram_clear"]
            and a["flags"]==d["flags"]==d["flags_after"]==b["flags"],"interrupted driver cleanup")
    require(a["before"]==r["base"]["before"]==r["end"]["final"]==b["profile"]
            and r["end"]["restored"] and r["end"]["returned"] and r["hdmi_back"]
            and b["identical"] and b["link"] and b["driver_absent"] and b["ram"]
            and r["finished"]<=b["time"] and b["onn"]["formats"]=="5,6,14" and b["onn"]["mode"]=="3",
            "interrupted profile restoration")
    require(len(b["samples"])==4 and all(s[1:5]==["PCM","48000","HDMI_PORT3","1"]
                and s[7:11]==["0","On","0","1"] and s[11] in ("2","6") for s in b["samples"]),
            "independent PCM check after interruption")
    print("Automatic stop",reason,"verified recovery. Warnings",r["errors"])

def verify(ev):
    verify_media(ev)
    verify_interruption(ev["first"],"source changed")
    verify_interruption(ev["optical"],"eARC or output mute changed")
    m=ev["media"]
    r=ev["trial"]
    x=r["core"]
    d=x["driver"]
    a,b=ev["before"],ev["post"]
    require(r["manual"] and r["ma"] and not r["video"] and not r["requests"] and
         r["files"]==a["files"]=={m["name"]:m["sha256"]} and r["session"]==a["session"] and
         r["settings"]["formats"]=="5,6,7,8,14" and r["profile"]["temporary"]["config"]=="TrueHD+dts",
         "manual HD setup")
    require(any(line.startswith("DIRECT core=true hd=true") for line in r["player"]),"HD availability")
    require(r["clean"] and r["player_exit"]==0 and r["confirmed_tail"] and x["source_done"] and
         r["tv_exit"]==0 and d["requested"] and d["unloaded"] and d["removed"] and d["restored"]
         and d["ram_clear"] and d["flags"]==d["flags_after"]==b["flags"],"driver cleanup")
    require(not r.get("tv_error") and not r.get("onn_error") and r["stop_requested"]<r["finished"]<b["utc"]
            and r["errors"]==["C5 no stable unmuted PCM"] and x["errors"]==["no stable unmuted PCM"],
            "unexpected completion or warning in retained run")
    require(a["before"]==r["base"]["before"]==r["end"]["final"]==b["before"] and
         r["end"]["restored"] and r["end"]["returned"] and b["identical"] and b["absent"] and
         b["ram_clear"] and a["input"]==b["input"] and r["hdmi_back"] and
         b["onn"]==dict(app="NHK",started=1,mode="3",formats="5,6,14"),"restore mismatch")
    require(len(b["pcm"])==3 and len({v["underflow"] for v in b["pcm"]})==1
         and all(p["row"][1:12]==["PCM","48000","HDMI_PORT3","1","PCM","2",
         "0","On","0","1","2"] for p in b["pcm"]),"stock PCM")
    n=ev["nhk"]
    require(n["moving"] and n["active_tracks"]==1 and n["nhk_in_foreground"] and
            0<n["last_frame_ns"][0]<n["last_frame_ns"][1],"NHK")
    formats=Counter((s[1],s[2]) for s in x["samples"])
    log=r.get("audio_events") or x["log"]
    accepted=[s for s in log if "hd status codec=7 output-type=3 matched=1" in s and
                 "adec1-codec=51 started=1 decoder=1: accepted" in s]
    output=[s for s in log if "eARC Output Format : 1, 192000" in s]
    require(len(accepted)==len(output)==2 and formats[("DTS_HD","192000")]>0,"HD event")
    require(all(s[8:10]==["On","0"] for s in x["samples"]),"eARC changed in final session")
    def event_time(line):
        return float(line.split("]")[0].strip("[ "))
    for start,signal in zip(accepted,output):
        require(0<event_time(signal)-event_time(start)<1 and any(
            s[1:5]==["DTS_HD","192000","HDMI_PORT3","1"] and
            abs(s[0]/1e6-event_time(signal))<2 for s in x["samples"]),"event timing")
    h=ev["hdmi_changes"]
    require(h[0]["audio"][:-1]==h[1]["audio"][:-1] and
            {"3d1ec0","5f7e07"}<=set(h[0]["audio"]) and h[0]["audio"][-1]=="670400"
            and h[1]["audio"][-1]=="675400" and h[1]["hash"]==r["profile"]["temporary"]["ports"][0],
            "sound setting comparison")
    require(any(s["driver"] and all(q[1:3]==["PCM","48000"] and q[8:12]==["On","0","1","2"]
            for q in s["samples"]) and any(len(t)==3 and t[2]=="Plex" and not t[1] and
            abs((datetime.fromisoformat(t[0])-datetime.fromisoformat(s["utc"])).total_seconds())<3
            for t in ev["source_observations"]) for s in ev["monitor"]),"Plex silent interval")
    require(any(len(q)==3 and q[2]=="Plex" and r["launch"]<=q[0]<=r["finished"]
                and any("(AUDIO_FORMAT_DTS_HD)" in line for line in q[1])
                and "Sample rate: 48000 Hz" in q[1] for q in ev["source_observations"]),"Plex HD output")
    require(ev["listener"]["plex_receiver"]=="DTS-HD Master Audio / DTS-HD MA",
            "receiver report missing")
    require(ev["after_files"]=={k["name"]:k["sha256"] for k in (m,ev["comparison"])},"Onn clips after playback")
    print("Yamaha input reported by listener",ev["listener"]["plex_receiver"])
    print("Sampled HDMI formats",formats)
    print("Logged event 7 acceptances",len(accepted),"192 kHz output events",len(output))
    print("Warnings",r["errors"],"restoration verified")
    return dict(verified=True,samples=len(x["samples"]),hd_events_logged=len(accepted),out192=len(output))

if __name__=="__main__":
    verify(json.loads((HERE/"vlc-ma-live.json").read_text()))
