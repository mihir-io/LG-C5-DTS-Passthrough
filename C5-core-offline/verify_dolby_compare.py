"""Offline checks for the Dolby comparison. No device or network access.
The writer byte count, Android head, TV route and physical display are
independent observations. Keep the failed exact-head check in the evidence.
"""
import json,re,hashlib
from decimal import Decimal
from pathlib import Path
from verify_core_live import pcm,check,NORMAL,STOCK

def verify(d):
    v=d["trial"]
    prev=d["aborted"]
    check(prev["player"]["exit"]!=0 and "partial burst" in prev["player"]["error"]
        and prev["tv"]["baseline_back"] and prev["removed"] and prev["after"]==NORMAL,
        "aborted trial")
    r=v["tv"]
    p=v["player"]
    source=p["out"]
    check(d["receiver"]==["No Decoder","PCM"],"physical observation")
    check(v["before"]==v["after"]==NORMAL and v["link_after"]==STOCK and v["removed"] and
        p["exit"]==v["tv_exit"]==0 and not any(k.endswith("error") or k=="timeout" for k in v),
        "playback and cleanup")
    check(p["idle"]==dict(NORMAL,app="home",started=0) and source[0]=="AC3 true true "+STOCK
        and source[-1].endswith(" eof "+STOCK),"source and PCM trailer")
    b=(Path(__file__).resolve().parent.parent/"Stage2-core/control/ac3.iec").read_bytes()
    check(len(b)==250*6144 and hashlib.sha256(b).hexdigest()==v["iec"],"fixture")
    carrier,=[x.split() for x in source if x.startswith("CARRIER ")]
    end,=[x.split() for x in source if x.startswith("END ")]
    check(carrier[1]=="bytes="+str(2*len(b)) and carrier[2]=="partial=0" and
          end[1]=="500" and end[3]=="0" and 16000<=int(end[4])<16800,"source completion")
    delta=int(end[2])-2*len(b)//4
    check(not v["success"] and delta==176,"preserve Android head difference")
    check(all(x.endswith(" true") for x in source if x.startswith("SENT ")),"HDMI route")
    check(not r["active"] and r["absent"] and r["unchanged"] and not r["errors"] and
          r["source_released"] and r["trailer_ack"] and r["baseline_back"] and
          r["attempted"]==[1,0],"session")
    rows=r["stream"]+r["trailer"]
    check(len(rows)==757 and all(x[8]==x[9]==1 and x[11] in (1,None) and x[15] in (1,None)
          and x[6]=="On" for x in rows) and sum(x[15]==1 for x in rows)==245,"output mute")
    ac=[x for x in r["stream"] if x[1:6]==["AC3",48000,"AC3",1,6] and x[7]==[2,2,0,0,0]]
    detailed=[x for x in ac if x[11]]
    check(len(ac)==640 and len(detailed)==213 and all(x[13:15]==[1,1] for x in detailed)
        and all(y[12]>x[12] for x,y in zip(detailed,detailed[1:])),"AC-3 path")
    def when(part,key):
        line,=[s for s in r[part] if key in s]
        return int(Decimal(re.match(r"^\[\s*(\d+[.]\d+)\]",line)[1])*1000000)
    on=when("early","eARC Output Format : 1, 48000")
    off=when("late","eARC Output Format : 0, 48000")
    check(r["began"]<on<when("early","ARC ac3 ")<off<when("late","ARC pcm ")<r["finished"],
          "audio log sequence")
    for k in ("pre","post"):
        a=d[k]
        check(a["digest"]==v["digest"] and a["onn"]==NORMAL and a["link"]==STOCK
            and a["tv"]["ram_clear"] and a["tv"]["audio_absent"] and len(a["tv"]["pcm"])==3
            and all(pcm(x,r["base"],0) for x in a["tv"]["pcm"]),"independent "+k)
    for k in ("config","connected","ports","templates","db","taint"):
        check(d["pre"]["tv"][k]==d["post"]["tv"][k],"changed "+k)
    check(len(r["after"])==2 and all(pcm(x,r["base"],0) for x in r["after"])
        and all(pcm(x,r["base"],1) for x in r["hold"]+r["stable"]),"local PCM")
    n=d["nhk"]
    check(n["moving"] and n["nhk_in_foreground"] and n["active_tracks"]==1 and
          0<n["last_frame_ns"][0]<n["last_frame_ns"][1],"NHK")
    return dict(nonpcm_seconds=(off-on)/1e6,AC3_samples=len(ac),mute_samples=len(rows),
                head_difference_frames=delta,receiver=d["receiver"],NHK=n["moving"])

if __name__=="__main__":
    print(verify(json.loads(Path(__file__).with_name("dolby-comparison.json").read_text())))
