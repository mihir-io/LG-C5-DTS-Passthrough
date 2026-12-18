"""Check the saved C5 interruption record offline. No SSH, ADB or playback."""
from hashlib import sha256
import json
import re
from pathlib import Path
from route_drop import check,program,LINK,DEX,FIX
from pcm_observe import observed,PCM,BUILD
from format_observer import matches,AC3

root=Path(__file__).resolve().parent
rec=json.loads((root/"route-drop-live.json").read_text(encoding="utf-8"))
check(sha256((root.parent/"Stage2-core/control/ac3.iec").read_bytes()).hexdigest()==FIX,"sample")
for name,active in (("rehearsal",False),("live",True)):
    q=rec[name]
    t=q["tv"]
    check(q["success"] and q["removed"] and q["mode"]==("once" if active else "rehearse"),"mode")
    check(q["source_exit"]==q["tv_exit"]==0 and not t["errors"] and t["baseline_back"],"exit")
    check(q["before"]==q["after"] and q["edid"]==LINK and q["dex"]==DEX and q["fixture"]==FIX,
          "Onn state")
    check(q["program"]==sha256(program(active).encode()).hexdigest(),"program")
    for file,digest in q["sha256_lf"].items():
        check(sha256((root/file).read_text(encoding="ascii").encode()).hexdigest()==digest,file)
    check(t["attempted"]==([1,0] if active else []) and t["active"]==active,"writes")
    check(t["switch_exit"]==73 and t["cue_us"]<t["confirmed_us"]<t["loss_us"]<t["restore_us"],
          "controller lifetime")
    check(len(t["hold"])==2 and all(matches(t["base"],s,int(active)) and
          s["graph"]==t["base"]["graph"] for s in t["hold"]),"hold")
    if not active:
        check(len(q["source"])==1 and q["source"][0].startswith("REHEARSED_EOF ")
              and all(r[8:10]==[0,0] and r[1]=="PCM" and r[7]==PCM for r in t["rows"]),"preview")

log=rec["live"]
t=log["tv"]
base=t["base"]
rows=t["rows"]
n=t["switch_rows"]
check(log["before"]==dict(app="home",started=0,mode="3",formats="5,6,14"),"source baseline")
check(len(rows)==164 and all(r[8:10]==[1,1] and r[6]=="On" and r[11] in (None,1)
      and r[15] in (None,1) for r in rows),"sampled mute")
check(sum(r[11]==r[15]==1 for r in rows)==34,"spot checks")
check(all(0<b[0]-a[0]<=34811 for a,b in zip(rows,rows[1:])),"sample gaps")
check(rows[n-1][0]<t["confirmed_us"]<t["loss_us"]<rows[n][0],"loss boundary")
check(all(r[1]=="NO_AUDIO" and r[4]==0 and r[7]==[2,1,0,0,1] and r[11]==r[15]==1
          for r in rows[n-1:n+1]),"partial route across exit")
check(sum(r[7]==[2,1,0,0,1] for r in rows)==33 and
      all(r[7]!=AC3 and r[1]!="AC3" for r in rows),"interrupted before completed switch")
def pcm(r):
    return r[1:7]==["PCM",48000,"PCM",1,2,"On"] and r[7]==PCM
first=next(r[0] for r in rows[n:] if pcm(r))
check(pcm(rows[0]) and first-t["loss_us"]==814261 and
      all(pcm(r) and r[10]==19 for r in rows if r[0]>=first),"PCM return")
check(base["underflow"]==10 and observed(base)==(0,0,0),"baseline")
fresh=rec["independent"]
check(fresh["mode"]=="read-only" and fresh["build"]==BUILD and fresh["utc"]>log["finished"],"postflight")
post=t["after"]+fresh["samples"]
graph,bit=t["restore_precondition"]
check(len(t["stable"])==2 and len(t["after"])==2 and len(fresh["samples"])==3 and bit==1,"counts")
check(graph!=base["graph"] and all(s["underflow"]==19 and s["graph"]==graph
      for s in t["stable"]+post),"recovered graph")
check(all(matches(base,s,1) for s in t["stable"]) and all(matches(base,s,0) for s in post),"route")
stream=log["source"]
check(any(re.fullmatch(r"AC3_END sent=13 head=12464 underruns=0 cancelled=true at=\d+",s)
          for s in stream),"cancelled source")
release,=[s for s in stream if s.startswith("RELEASE eof ")]
a,b=map(int,release.split()[2:])
check(b-a==126033 and any(s.startswith("PCM_END frames=96000 ") for s in stream)
      and stream[-1].endswith(LINK),"Onn release and PCM")
nhk=rec["nhk_after"]
check(nhk["active_tracks"]==1 and nhk["last_frame_ns"][1]>nhk["last_frame_ns"][0]
      and nhk["adb_disconnected"],"NHK return")
print("PASS. C5 fallback on both sides of child exit, 164 muted observations,",
      "recovered stereo at +814.261 ms, 5 post-restore checks and Onn cleanup.",
      "Onn EOF to release was 126.033 ms.")
