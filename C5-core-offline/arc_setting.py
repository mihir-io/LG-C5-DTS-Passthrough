"""Evidence from both the menu owner and the independent output observer."""
import re
from arc_limit import TRIPS, check_sources, limited_profile
from arc_edid import digest
from arc_stock import fedora_result
from arc_guard import arc_window,arc_signal,arc_event,arc_link
from arc_return import source_continuity
from firmware import check


def verify_setting(t,r):
    v=r["tv"]
    w=v["setting"]
    b=v["back"]
    key,normal,away=TRIPS[r["experiment"]]
    events=w["result"]["events"]
    def entry(k):
        return next(row for row in events if row[1]==k)
    start,_,temp=entry("requested")
    observed,_,during=entry("selected")
    end,_,ret=entry("return")
    finish,_,original=entry("settled")
    check(not w["result"]["errors"] and w["status"]==0 and
          v["last"]["end"]<start<observed<end<finish<=w["returned"]["begin"] and
          end==b["request"] and w["old"]==w["final_menu"]==original and
          original[key]==normal==ret and during[key]==away==temp,"menu evidence")
    mid=[f for f in w["transition"] if observed<=f["begin"]<end]
    check(len(mid)>2 and all(f["owner"]==t.owner for f in w["transition"]) and
          all(f["outputs"][1][:3]==["0","0","0"] and f["outputs"][3][0]=="Off"
          for f in w["transition"]),"secondary output or owner changed")
    if key=="soundOutput":
        check(any(f["arc_on"]=="0" or f["outputs"][2][0:2]!=["1","1"] for f in mid),
              "no physical ARC suspension")
    check_sources(t,r["resume_sources"],True)
    expected=limited_profile(t,both=True)
    target=expected["links"][2]
    s=b["last"]
    arc_link(s,3,t.owner,regenerated=True)
    check(s["db"]==t.db and all(s[k]==expected[k] for k in ("info","menu","controls","services","cache","state"))
          and [digest(bytes.fromhex(p)) for p in s["ports"]]==expected["links"]
          and b["ready"]<=b["frames"][0]["begin"]<s["end"]<v["driver"]["stopped_us"],
          "return scope")
    slot=arc_window(b["frames"],3,"DTS",t.owner,target)
    tail=[f for f in b["frames"] if f["end"]>=b["frames"][-1]["end"]-2300000]+[s["sample"]]
    check(all(arc_signal(f,3,"DTS",t.owner,target)==slot for f in tail) and
          all(f["outputs"][2][3]=="Pass-Through" for f in tail) and
          len({f["arc_fields"]["Underflow"] for f in tail})==1,"unstable return")
    check(b["stats"]["hd_status_accepts"]==v["driver"]["counters"]["hd_status_accepts"] and
          b["stats"]["hd_name_fixes"]==b["stats"]["format_changes"]==0 and
          b["stats"]["gate_open"]==b["stats"]["probe_registered"]==1,"driver state")
    stamps=[]
    for line in v["log"]:
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",line)
        if m and end<int(m[1])*1000000+int(m[2])<=s["end"]:
            stamps.append((int(m[1])*1000000+int(m[2]),line))
    output_events=[x for x in stamps if "_cb_output_status" in x[1] and " ARC " in x[1]]
    event=None
    if output_events:
        event=arc_event(v["log"],end,s["end"],"DTS",slot)
        fmt=[(at,line) for at,line in stamps if "eARC Output Format :" in line]
        check(fmt and 0<=event-fmt[-1][0]<100000 and "Output Format : 1, 48000" in fmt[-1][1]
              and tail[0]["begin"]>=event,"no matching 48 kHz transition")
    else:
        # Only accept an uninterrupted route if every sampled point was valid.
        check(key=="soundOutputDigital" and not w["repairs"] and
              b["stats"]["hd_status_accepts"]==v["stats"]["hd_status_accepts"] and
              all(arc_signal(f,3,"DTS",t.owner,target)==slot for f in w["transition"]+b["frames"]),
              "no proof of continued output")
    reopened="fed_first" in r
    if reopened:
        first=r["fed_first"]
        check(first["events"][-1][0]=="done" and
              first["events"][-1][1][2:4]==[[4,130,0,2],"closed"] and
              first["events"][0][1][1]!=r["fed"]["events"][0][1][1],"source attribution")
        samples=first["events"][1:-1]
        if samples and samples[-1][1][2]!=target:
            samples=samples[:-1]
        fedora_result(dict(first,events=first["events"][:1]+samples+first["events"][-1:]),"DTS",target)
    else:
        source_continuity(r["fed"]["events"],(s["begin"]-v["last"]["begin"])/1e6)
    check(len(r["fed"]["events"])>=7,"short Fedora return")
    changed=[p for p in (1,3) if any((f["input1"] if p==1 else f["edid"])!=expected["links"][p-1]
             for f in w["transition"])]
    return dict(setting=key,away=away,driver=t.owner,changed=changed,repairs=[p for p,_ in w["repairs"]],
                player_reopened=reopened,steady_samples=len(tail),steady_us=tail[-1]["end"]-tail[0]["begin"],
                return_event_us=event-end if event else None)
