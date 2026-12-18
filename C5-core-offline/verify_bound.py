"""Replay each captured phase and check independent return to stock, entirely offline."""
import sys

from arc_live import (accepted_stream, controls, verify_cleanup, validate_diagnostic,
                      verify_return, yamaha_probe, check_control)
from arc_limit import limited_profile,check_sources,verify_limited
from arc_return import verify_switch
from arc_guard import arc_event
from verify_arc import record
from firmware import check


def verify(tag, *, post=True, original=False):
    r=record(tag)
    v=r["tv"]
    t=controls("bounded-pcm","bounded-dd")
    when=validate_diagnostic(t,"bounded-audit")
    check(not r["audible"] and r["guarded"] and r["generated"] and r["restored"] and
          r["experiment"] in ("switch","core","auto","speaker") and
          r["switching"]==(r["experiment"]=="switch"),"trial scope")
    steps=r["stages"]
    check(list(steps)==["baseline","policy","waiting","settled"],"stage order")
    now,s=steps["baseline"]
    check(s["begin"]>when,"boot changed")
    if r["experiment"]!="core":
        warm=record(tag+"-pcm")
        check(check_control(warm)==t.plan and warm["tv"]["after"]["end"]<s["begin"]
              and warm["nhk_after"][1]<r["nhk_before"][0],"stock PCM preparation")
    t.prepare(s,r["fed_before"],now,probe_rx=bytes.fromhex(r["receiver"]))
    now,s=steps["policy"]
    from resident_model import support
    import ast
    known=ast.literal_eval(support().split("CHANGED_DB=")[1].splitlines()[0])
    t.announcement(s,now,known["configd_factory_db.json"])
    now,(s,c)=steps["waiting"]
    t.waiting(s,c,now)
    now,(s,c)=steps["settled"]
    t.generated_ready(s,c,now,limited_profile(t,both=bool(v.get("published"))),r["fed_trial"])
    verify_cleanup(t,r)
    output=accepted_stream(t,r)
    if original:
        check(tag=="bounded-core01" and r["errors"]==["ValueError DTS carrier"] and not r["confirmed"],
              "different initial rejection")
        # Preserve the failed verdict in the capture and report separately.
        r=dict(r,errors=[],output=output)
    else:
        check(r["confirmed"] and not r["errors"] and r["output"]==output,"original verdict changed")
    extra=verify_limited(t,r)
    if not original:check(extra==r["restricted"],"restriction evidence changed")
    if r["switching"]:
        recovery=verify_switch(t,r)
        check(r["recovery"]==recovery,"return changed")
        extra["recovery"]=recovery
    if r["experiment"] in ("auto","speaker"):
        b=v["back"]
        source=[f for f in b["frames"] if f["hdmi"][:4]==["1","1","DTS","48000"]
                and all(int(x)>0 for x in f["hdmi"][4:])]
        check(source and source[0]["begin"]>=b["ready"] and b["request"]<b["ready"],
              "missing new HDMI data")
        if extra["settings"]["return_event_us"] is not None:
            callback=b["request"]+extra["settings"]["return_event_us"]
            extra["first_sample_relative_us"]=callback-source[0]["begin"]
        check(v["setting"]["result"]["events"][-1][1]=="settled" and all(
              beat["gate_open"]==beat["probe_registered"]==1 and
              beat["format_changes"]==beat["hd_name_fixes"]==beat["app_overrides"]==0
              for _,beat in v["setting"]["beats"]),"unexpected driver scope")
    if post:
        p=record("post-"+tag)
        check(p["tv"]["begin"]>v["after"]["end"] and p["ram_clear"] and
              p["nhk"][0]["app"]=="NHK" and p["nhk"][0]["started"]==1 and
              p["nhk"][1][1]>p["nhk"][1][0]>r["nhk_after"][1] and
              yamaha_probe(p["tv"],t.plan,bytes.fromhex(p["receiver"])),"independent snapshot")
        check_sources(t,p["fed"],False)
        verify_return(t,p["tv"],p["fed"])
        final=v.get("back",v)["last"]["end"]
        held=[f["frame"] for f in v["driver"]["held_pcm"]]
        from arc_guard import arc_signal
        from arc_limit import settings
        known=settings(t)
        check(len(held)>=3 and held[0]["begin"]>final and held[-1]["end"]<v["driver"]["stopped_us"] and
              all(f["edid"] in (known["LINKS"][0],known["CORE_LINKS"][0],known["WIDE_LINKS"][0])
                  and arc_signal(f,1,"PCM",t.owner,f["edid"])==1 for f in held),
              "unstable PCM at driver removal")
        extra["pcm"]=arc_event(p["log"],final,p["tv"]["begin"],"PCM",1)
        check(extra["pcm"]<v["driver"]["stopped_us"],"missing PCM return")
        if r["experiment"] in ("auto","speaker"):
            check(p["tv"]["options"]==record("post-bounded-switch01")["tv"]["options"],
                  "unexpected HDMI 1 sound menu history")
    return dict(tag=tag,original_rejection=original,first=output,**extra)


if __name__=="__main__":
    for tag in sys.argv[1:]:
        print(verify(tag,original=tag=="bounded-core01"))
