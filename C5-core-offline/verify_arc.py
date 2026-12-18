"""Offline review of the C5's direct Yamaha ARC captures. No live controls."""
from copy import deepcopy
import json
import re

from arc_live import (DIR, controls, validate_diagnostic, verify_return, verify_cleanup,
                      generated_profile, accepted_stream)
from arc_stock import check_control, fedora_result
from arc_sync import screen_result
from arc_return import verify_switch
from arc_guard import arc_event
from arc_edid import AC3, DTS, DTS_HD, PCM, coding, core_block, descriptors, layout, rebuild
from firmware import check


def record(tag):
    return json.loads((DIR/(tag+".json")).read_text())


def check_advertising(run):
    """Compare the two inputs as seen by the C5. Only HDMI 3 has a source readback."""
    tv=run["tv"]
    stock=run["stages"]["baseline"][1]["ports"]
    first=tv["last"]["ports"]
    both=tv["back"]["last"]["ports"]
    check(first[0]==stock[0] and first[2]==both[2]==run["fed_trial"]["edid"] and
          tv["away"]["last"]["ports"]==both and tv["after"]["ports"]==stock,
          "unexpected profile across input change")
    def codes(raw):
        return [coding(s) for s in descriptors(layout(raw).audio)]
    plans={}
    for index in (0,2):
        original=bytes.fromhex(stock[index])
        live=bytes.fromhex(both[index])
        saved=layout(original)
        check(codes(original)==[PCM,AC3] and codes(live)==[PCM,AC3,DTS,DTS_HD],
              "unexpected direct ARC capabilities")
        # This is a local byte comparison, never a request to publish an EDID.
        block=core_block(saved.audio)
        limited=rebuild(live,block,saved.speaker)
        check(codes(limited)==[PCM,AC3,DTS] and
              limited==rebuild(original,block,saved.speaker) and
              rebuild(limited,saved.audio,saved.speaker)==original,
              "direct ARC simulation changed unrelated capabilities")
        plans["hdmi"+str(index+1)]=dict(observed=layout(live).audio.hex(),
                                         simulated=block.hex(),source_readback=index==2)
    return plans


def check_direct(run, post):
    t=controls()
    diag=validate_diagnostic(t,"audit03")
    check(run["guarded"] and run["generated"],"unexpected profile")
    if run["errors"]:
        check(run["errors"]==["ValueError NHK unavailable"] and not run["confirmed"]
              and not run["restored"],"unexpected original outcome")
    else:
        check(run["confirmed"] and run["restored"],"original run incomplete")
    stage=run["stages"]
    check(list(stage)==["baseline","policy","waiting","settled"],"session order")
    now,s=stage["baseline"]
    check(s["begin"]>diag,"wrong boot")
    t.prepare(s,run["fed_before"],now,probe_rx=bytes.fromhex(run["receiver"]))
    now,s=stage["policy"]
    factory=json.loads((DIR.parent/"advertise/model1.json").read_text())[
        "samples"][-1]["db"]["configd_factory_db.json"]
    t.announcement(s,now,factory)
    now,(s,c)=stage["waiting"]
    t.waiting(s,c,now)
    now,(s,c)=stage["settled"]
    t.generated_ready(s,c,now,generated_profile(t),run["fed_trial"])
    output=accepted_stream(t,run)
    if not run["errors"]:
        check(run["output"]==output and post["nhk"][1][0]>run["nhk_after"][1],
              "repeat measurements changed")
        verify_cleanup(t,run)
    tv=run["tv"]
    switching=run.get("switching",False)
    check(tv["owner"]==t.owner and tv["driver"]["counters"]["hd_status_accepts"]==(2 if switching else 1) and
          tv["cleanup"]==dict(requested=True,restored=True,requests=0,cycle=True),"unexpected cleanup")
    check(tv["last"]["end"]<tv["after"]["begin"]<post["tv"]["begin"] and post["ram_clear"],
          "independent check not later")
    verify_return(t,tv["after"],run["fed_after"])
    verify_return(t,post["tv"],post["fed"])
    app,frames=post["nhk"]
    check(app["app"]=="NHK" and app["started"]==1 and
          frames[1]>frames[0]>run["nhk_before"][1],"no later moving NHK")
    # Keep the original failed check intact. Supply a second, later observation.
    review=dict(run,nhk_after=frames)
    verify_cleanup(t,review)
    check(review["restored"],"unverified removal")
    end_of_stream=tv["back"]["last"]["end"] if switching else tv["last"]["end"]
    pcm=arc_event(post["log"],end_of_stream,post["tv"]["begin"],"PCM",1)
    check(pcm<tv["driver"]["stopped_us"],"no return before removal")
    if switching:
        recovery=verify_switch(t,run)
        check(recovery==run["recovery"],"switch result changed")
        output["recovery"]=recovery
        output["advertising"]=check_advertising(run)
        output["return_to_pcm_us"]=pcm-tv["back"]["request"]-recovery["back"]["callback_us"]
    else:
        output["to_pcm_us"]=pcm-output["event_us"]
    output["input_samples"]=len(tv["frames"])
    output["switch_to_source_ready_us"]=stage["settled"][0]-tv["switch"]
    output["verified_afterward"]=True
    if run.get("audible"):
        flashes=screen_result(run["fed"],channels=run.get("channels",False))
        check(run["flash_ms"]==flashes,"cue readback changed")
        output["cues"]=len(flashes)
        output["max_source_draw_offset_ms"]=max(flashes)
    return output


def review():
    t=controls()
    check(check_control(record("pcm04"))==t.plan,"PCM recheck")
    stock=record("core02")
    verify_return(t,stock["tv"]["after"],stock["fed_after"])
    fedora_result(stock["fed"],"DTS",t.plan.hashes[1])
    frames=stock["tv"]["frames"]
    check(len(frames)>8 and all(f["hdmi"][:4]==["1","1","DTS","48000"] and
          f["outputs"][2][3]=="PCM" for f in frames) and
          all(stock["tv"]["stats"][key]==0 for key in ("input_starts","hd_status_accepts"))
          and stock["restored"],"unexpected factory profile result")
    early=record("core03")["tv"]
    post=record("post03")
    times=[]
    for row in post["log"]:
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\].*_cb_output_status.* ARC ",row)
        if m:
            times.append(int(m[1])*1000000+int(m[2]))
    check(len(times)==2 and early["switch"]<times[0]<times[1]<early["driver"]["stopped_us"],
          "unexpected output history")
    event=arc_event(post["log"],early["switch"],times[0],"DTS",0)
    end=arc_event(post["log"],event,early["driver"]["stopped_us"],"PCM",0)
    check(end>event and post["tv"]["db"]==t.base["db"], "unguarded profile")
    restore=record("restore03")
    s=deepcopy(restore["after"])
    s["controls"]["data"].sort(key=lambda row:row["inputPort"],reverse=True)
    verify_return(t,s,restore["fed"])
    stale=record("core04")
    check("fed" not in stale and stale["tv"]["regenerated"]["sample"]["hdmi"][2:]==
          ["DTS","0","0","0"],"stale indication")
    verify_return(t,stale["tv"]["after"],stale["fed_after"])
    def prepared(tag,audible):
        warm=record(tag+"-pcm")
        repeat=record(tag)
        check(repeat.get("audible",False)==audible and check_control(warm)==t.plan and
              warm["tv"]["after"]["end"]<repeat["stages"]["baseline"][1]["begin"] and
              repeat["nhk_before"][0]>warm["nhk_after"][1],"repeat PCM preparation")
        return check_direct(repeat,record("post-"+tag))
    return dict(stock_dts_samples=len(frames),initial_to_pcm_us=end-event,
                after_negotiation=check_direct(record("core05"),record("post05")),
                automated_repeat=prepared("repeat02",False),audible=prepared("listen01",True),
                input_switch=prepared("switch02",False),channels=prepared("channels01",True))


if __name__=="__main__":
    print(json.dumps(review(),indent=2))
