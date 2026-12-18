"""Evidence of continued source playback and fresh ARC lock on each leg."""
import re

from arc_guard import arc_signal,arc_event
from arc_switch_tv import published_route
from arc_supervisor import counters
from firmware import check


def with_clock(script):
    """Add the kernel PCM hardware position to each observation in the silent source."""
    before=b'                msg("sample",[round(time.monotonic()-start,3),good,dig,stats[0]])'
    after=br'''                row=read_pcm("status")
                pos=re.search(r"(?m)^hw_ptr\s*:\s*(\d+)",row)
                must(pos and "RUNNING" in row and re.search(
                     r"owner_pid\s*:\s*"+str(p.pid)+r"\b",row),"source lost")
                msg("sample",[round(time.monotonic()-start,3),good,dig,stats[0],int(pos[1]),p.pid])'''
    check(script.count(before)==1,"unexpected silent source")
    new=script.replace(before,after)
    compile(new,"<ARC source position>","exec")
    return new


def source_continuity(data,span):
    samples=[v for k,v in data if k=="sample"]
    pid=data[0][1][1]
    check(len(samples)>10 and all(len(v)==6 and v[5]==pid for v in samples),
          "no continuous hardware clock evidence")
    for a,b in zip(samples,samples[1:]):
        dt=b[0]-a[0]
        check(0<dt<1.35 and b[3]>=a[3] and b[4]>a[4] and
              abs((b[4]-a[4])-48000*dt)<2400,"HDMI clock stalled or discontinuous")
    duration=samples[-1][0]-samples[0][0]
    rate=(samples[-1][4]-samples[0][4])/duration
    check(duration>span and abs(rate-48000)<240,"source rate or coverage")
    return round(rate,1)


def verify_switch(t,r):
    tv=r["tv"]
    check(r["switching"] and not r["audible"] and t.state=="observed" and
          t.owner==tv["owner"] and r["restored"],"missing first leg or restoration")
    check(tv["last"]["end"]<tv["away"]["request"]<tv["away"]["last"]["end"]<
          tv["back"]["request"]<tv["back"]["last"]["end"]<tv["driver"]["stopped_us"],
          "invalid switch timeline")
    data=r["fed"]["events"]
    samples=[v for k,v in data if k=="sample"]
    check(data[0][0]=="ready" and data[-1][0]=="done" and len(samples)==len(data)-2 and
          all(v[1] and v[2]==t.generated["links"][2] for v in samples),
          "Fedora stream continuity not proven")
    rate=source_continuity(data,(tv["back"]["last"]["end"]-tv["last"]["end"])/1e6)
    summary=dict(fedora_pid=data[0][1][1],source_samples=len(samples),rate=rate)
    # Apply the existing resident driver's limits to successive observations,
    # including LG's repeated routing requests during one return.
    beats=tv["beats"]
    check(beats[0][0]<tv["last"]["begin"] and beats[-1][0]>=tv["back"]["last"]["end"],
          "incomplete monitor")
    for (a,prev),(b,cur) in zip(beats,beats[1:]):
        check(0<b-a<1800000 and all(0<=cur[k]-prev[k]<=limit for k,limit in
              (("input_starts",1),("calls_matched",5),("mute_fixes",8),("hd_status_accepts",1)))
              and cur["hd_name_fixes"]==cur["format_changes"]==cur["app_overrides"]==0,
              "unexpected per-transition activity")
    for name,port,codec,n in (("away",1,"PCM",1),("back",3,"DTS",2)):
        leg=tv[name]
        s=leg["last"]
        target=published_route(s,port,t.owner,t.generated,t.db)
        c=leg["stats"]
        check(c["input_starts"]==c["hd_status_accepts"]==n and
              c["calls_matched"]==c["overrides"] and c["hd_name_fixes"]==0 and
              c["gate_open"]==c["probe_registered"]==1 and c["mode"]==7,"driver change")
        if name=="away":
            counters(c,True)
        else:
            old=tv["away"]["stats"]
            check(c["input_properties"]>old["input_properties"] and
                  c["calls_matched"]>old["calls_matched"] and
                  c["app_route"]==c["mix_clears"]==c["format_changes"]==0 and
                  c["gate_opened_by_us"]==c["selftest_passed"]==1,"invalid return scope")
        slot=arc_signal(s["sample"],port,codec,t.owner,target)
        when=arc_event(tv["log"],leg["request"],s["end"],codec,slot)
        tail=leg["frames"]+[s["sample"]]
        check(len(tail)>=7 and all(arc_signal(f,port,codec,t.owner,target)==slot
              for f in tail) and all(0<=b["begin"]-a["end"]<1000000
              for a,b in zip(tail,tail[1:])),"unstable return")
        check(len({f["arc_fields"]["Underflow"] for f in tail})==1 and
              len({tuple(f["outputs"][2]) for f in tail})==1 and
              tail[0]["begin"]>=when,"unstable output or missed lock")
        if codec=="DTS":
            changes=[]
            for line in tv["log"]:
                m=re.match(r"^\[\s*(\d+)\.(\d{6})\].*audio_hal_earc_set_output_format\s+\d+: "
                           r"eARC Output Format : (\d+), (\d+)",line)
                if m and leg["request"]<int(m[1])*1000000+int(m[2])<=s["end"]:
                    changes.append((int(m[1])*1000000+int(m[2]),m[3],m[4]))
            check(changes and 0<=when-changes[-1][0]<100000 and
                  changes[-1][1:]==("1","48000"),"missing fresh non-PCM transition")
        summary[name]=dict(codec=codec,slot=slot,callback_us=when-leg["request"],
                           samples=len(tail),steady_us=tail[-1]["end"]-tail[0]["begin"])
    return summary
