"""Offline comparison of the C5 transition report. No device access."""
from pathlib import Path
from hashlib import sha256
import json
from format_host import make_program, summarize, check

root = Path(__file__).resolve().parent
ev = json.loads((root/"format-live.json").read_text(encoding="utf-8"))
for name, wanted in ev["sha256_lf"].items():
    check(sha256((root/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==wanted,name)
for name, active in (("preview",False), ("trial",True)):
    record=ev[name]
    check(sha256(make_program(active)).hexdigest()==record["digest"],"program changed")
    check(record["source_exit"]==record["tv_exit"]==0 and not record["tv_error"],"exit")
    check(summarize(record["result"])==record["analysis"],"summary changed")
check(ev["preview"]["preview_passed"] and not ev["preview"]["sent"],"preview")
trial=ev["trial"]
s=ev["source_info"]
check(s["initial_mode"]==s["final_mode"] and s["initial_enabled_formats"]==s["final_enabled_formats"]
      and s["temporary_files_removed"] and s["adb_transport_closed"],"Onn cleanup")
check(sha256((root.parent/"Stage2-core/control/ac3.iec").read_bytes()).hexdigest()==s["file_sha256"],"sample")
check(trial["source"][0].split()[-1]==s["final_edid_sha256"],"HDMI capabilities")
check(trial["sent"] and not trial.get("stop",False) and
      any(line.startswith("AC3_END sent=96 ") and "underruns=0 cancelled=false" in line
          for line in trial["source"]) and any(line.startswith("PCM_END frames=96000 ")
          for line in trial["source"]),"source playback")
r=trial["result"]
base=r["base"]
a=trial["analysis"]
rows=r["rows"]
check(not r["errors"] and r["attempted"]==[1,0] and r["baseline_back"],"restoration")
check(a["software_held"] and a["PCM_brackets"] and len(rows)==291,"trace")
check(all(0 < row[0] < r["watch_us"] and row[8:10]==[1,1] and row[15] in (None,1)
          and row[6]=="On" and row[11] in (None,1) for row in rows),"observation")
check(all(y[0]>x[0] for x,y in zip(rows,rows[1:])),"clock")
check(len(a["es_counts"])==21 and all(y>x for x,y in zip(a["es_counts"],a["es_counts"][1:])),
      "DSP progress")
check(a["AC3"]==105 and a["max_gap_us"]==40898 and sum(not x[7] for x in rows)==1,"route")
check(sum(x[1]=="NO_AUDIO" for x in rows)==23,"format edges")
keys=("controller","output","source","decoder","gain","pcm","mixer","arc_cache","controller_mute")
post=r["after"]+ev["independent_ssh"]["samples"]
check(len(post)==5 and all(all(row[k]==base[k] for k in keys) for row in post),"PCM status")
check(r["restore_precondition"]==[post[0]["graph"],1] and
      all(x["graph"]==post[0]["graph"] and x["underflow"]==84 for x in post),"stable return")
check(base["underflow"]==11 and all(x[10]==84 for x in rows if x[0]>=3719283),"underflow plateau")
check(ev["independent_ssh"]["earc"]==[1] and ev["independent_ssh"]["route"]==[2,1,2,0,0],"eARC")
print("PASS. All 291 mute samples, 105 AC-3 observations, 21 advancing DSP readings,",
      "five recovered PCM samples and Onn cleanup verified.")
