"""Offline check of removal reasons and session continuity across route changes."""
from pathlib import Path
import json,re
HERE=Path(__file__).resolve().parent

def require(ok,what):
    if not ok:raise ValueError(what)

def read(name):
    return json.loads((HERE/(name+".json")).read_text())

def check_run(name,r,trigger):
    c=r["core"]
    d=c["driver"]
    start,finish=d["timed_removal"]
    require(d["ready"] and d["active"] and d["requested"] and not d.get("stop_error")
            and d["window"]<c["samples"][0][0]<c["samples"][-1][0]<start<finish<=d["stopped_us"]
            and 0<finish-start<=4000000,name+" driver owner")
    require(d["unloaded"] and d["restored"] and d["removed"] and d["ram_clear"] and
            d["flags"]==d["flags_after"] and r["clean"] and r["end"]["restored"] and
            r["base"]["before"]==r["end"]["final"],name+" restoration")
    if trigger:
        require(trigger in c["errors"] and d["window"]<c["stop_clock"]<start and
                "stop_requested" not in r,name+" automatic stop")
    else:
        require(r["launch"]<r["stop_requested"]<r["finished"] and "stop_clock" not in c
                and not r["errors"] and c["source_done"],name+" requested stop")
    print(name,trigger or "explicit end","verified removal after",round(d["open_us"]/1e6,2),"s")

def run():
    first=read("vlc-ma-live")
    switch=read("input-switch-live")
    sound=read("sound-recovery-live")
    check_run("Initial input change",first["first"]["trial"],"source changed")
    check_run("Initial optical change",first["optical"]["trial"],"eARC or output mute changed")
    check_run("Revised input switch",switch["session"],None)
    check_run("Initial Auto pause",sound["first_auto_session"],"source return timed out")
    r=sound["session"]
    check_run("Both output changes",r,None)
    c=r["core"]
    d=c["driver"]
    initial,final=d["initial"],d["counters"]
    for k in ("input_starts","hd_status_accepts"):
        require((initial[k],final[k])==(0,3),k)
    for k in ("mode","selftest_passed","gate_open","probe_registered","input_probes_registered",
              "hd_probes_registered","mute_registered","gate_opened_by_us"):
        require(initial[k]==final[k] and final[k]>0,"registration changed "+k)
    def marker(part):
        return [round(float(re.match(r"^\[\s*(\d+\.\d+)",line)[1])*1e6)
                for line in r["audio_events"] if part in line]
    accepts=marker("decoder=1: accepted")
    signals=marker("eARC Output Format : 1, 192000")
    require(len(accepts)==len(signals)==3,"unexpected acceptance count")
    boundaries=[d["window"]]
    for test in ("dtshd-auto","dtshd-optical"):
        tv=sound[test]["tv"]
        require(tv["driver_after"] and tv["back"] and tv["final"] and not tv["errors"],test)
        boundaries.extend([tv["start"],tv["end"]])
    boundaries.append(d["timed_removal"][0])
    for i in range(3):
        require(boundaries[2*i]<accepts[i]<signals[i]<boundaries[2*i+1],"reacquisition order")
    require(all(s[0]<t[0] for s,t in zip(c["samples"],c["samples"][1:])),"boot clock discontinuity")
    print(len(c["samples"]),"samples,",c["renewals"],"renewals, three accepted DTS-HD starts in one active window")
    print("Whole kernel log available:",not d.get("playback_log_incomplete",False))

if __name__=="__main__":run()
