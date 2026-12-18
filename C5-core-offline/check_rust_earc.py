"""Read-only verification of Rust lab recordings, no device commands."""
from rust_lab import reference,owner_code,boot
from rust_host import pin,verified
from fedora_probe import get,checked,build,LINK,STOCK,TRIAL,profile
from firmware import check
from timing_probe import monitor
from verify_renew import time_of
from core_package import TRIAL_LINK
import sys

def moving(v,*,in_session=False):
    state,times,edid=v
    check(state["app"]=="NHK" and state["started"] and times[1]>times[0] and
        (edid==LINK or in_session and edid==TRIAL_LINK),"NHK")

def resumed(tag):
    # A hotplug can pause Android. Check the independent post-play reading.
    if tag.startswith("time-"):
        n={"ma05":33,"ma2":34,"core05":35,"core2":36}[tag[5:]]
        return moving(get("timing-nhk-"+str(n)))
    return moving(get("rust-nhk-"+tag),in_session=tag.startswith("rs-toggle"))

def owner(tag,ref_tag):
    ref=reference(ref_tag)
    r=get("fed-"+tag)
    t=r["core"]
    driver=t["driver"]
    trace=t["rust"]
    # The mixed session used the earlier adapter before repeated-arm support.
    previous={"auto38":"0852df01fdb9874c689710ae34f238b01119d6cdc73c525d20b780bf30830dfb",
              "auto40":"f3ddcd12e8db0b232ea54cd083cea8aac82a5786dd11595fb94b58094468b668"}
    expected=previous[tag] if tag in previous else checked(owner_code(ref)[0])
    check(r["session"]==expected,"wrong controller")
    check(r["exit"]==0 and not r["errors"] and not t["errors"] and t["resident"]["same_instance"],"supervisor")
    check(r["base"]["before"]==r["end"]["final"]==ref["profile"] and
          r["profile"]["temporary"]==profile(ref) and r["end"]["restored"] and r["end"]["model_restored"]
          and not r["end"]["alarm"] and r["fed"]==STOCK,"owner cleanup")
    check(driver["flags"]==driver["flags_after"] and not driver["counters"]["app_overrides"]
          and all(driver[k] for k in ("removed","unloaded","restored","ram_clear")),"driver cleanup")
    check(trace["pin"]==pin(verified()[0]) and trace["exit"]==0 and trace["events"][-1][2]["action"]=="release",
          "native release")
    resumed(tag)
    return trace

def validate(tag,ref_tag,trace=None,controller=None):
    r=get("fed-"+tag)
    ref=reference(ref_tag)
    t=r["tv"]
    check(not r["exit"] and not r["errors"] and not t["errors"] and t["instance"] and t["guard"]==0,"interrupted")
    check(t["front"]=="com.webos.app.hdmi3" and t["profile3"][:2]==[TRIAL,t["instance"]]
          and t["restored"][1:10]==ref["row"][1:10],"input or return")
    resumed(tag)
    codec=t["codec"]
    toggle=t["path"]=="earc"
    observer=monitor(codec,"earc") if toggle else build(codec)
    check(r["code"]==checked(observer if tag.startswith("time-") else boot(observer,ref)),"observer")
    hz,ch,code=("192000","8","7") if codec=="DTS_HD" else ("48000","2","5")
    check(t["final"][1:5]==[codec,hz,"HDMI_PORT1","1"] and t["final"][7:10]==["0","On","0"],"last signal")
    seq=t["signal"]
    check(all(s[1]==t["instance"] for s in seq) and
          seq[-1][2]-seq[0][2]==(2 if toggle else 1),"driver lifecycle")
    if toggle:
        check(t["menu_owner"]==0 and t["options_before"]==t["options_after"],"eARC toggle cleanup")
    points=[]
    for count in range(seq[0][2]+1,seq[-1][2]+1):
        good=[s[0] for s in seq if s[2]==count and s[3:7]==[TRIAL,"eARC","1","1"] and
              min(map(int,s[7:9]))>0 and s[9:11]==[codec,hz]]
        check(len(good)>=2 and good[-1]-good[0]>600000,"no sustained clock")
        if trace:
            check(any(t["switch"]<=at<t["return"] and op=="route" and
                      x["action"]==("core" if codec=="DTS" else "hd")
                      for at,op,x in trace["events"]),"no Rust lock")
        points.append(good)
    lines=t["out"]
    accept=[time_of(l) for l in lines if ("hd status codec="+code+" output-type=3 matched=0") in l and l.endswith(": accepted")]
    formats=[time_of(l) for l in lines if l.endswith("eARC Output Format : 1, "+hz)]
    outputs=[time_of(l) for l in lines if "ARC ??? "+ch+" ch" in l and hz+" Hz" in l and "_cb_output_status" in l]
    check(len(accept)==len(points) and all(any(0<=fmt-a<800000 and any(0<=cb-fmt<12000 for cb in outputs)
        for fmt in formats) for a in accept),"driver output")
    if toggle:
        menu={name:(at,value) for at,name,value in t["events"]}
        check(menu["target"][1]["eArcSupport"]=="off" and menu["settled"][1]==t["options_before"]
              and menu["request"][0]<menu["return_reply"][0] and len(formats)==2 and
              formats[0]<menu["request"][0]<menu["return_reply"][0]<formats[1],"toggle history")
        ends=[menu["request"][0],t["return"]]
        if controller:
            from verify_timing import observed_activation
            back=menu["return_reply"][0]
            off=next(v[0] for v in t["rows"] if v[0]>menu["request"][0] and v[8]=="Off")
            on=next(v[0] for v in t["rows"] if v[0]>max(back,off) and v[8:10]==["On","0"])
            observed_activation(controller,t,back,formats[-1],on)
            check(any(op=="proof" and reply["action"]=="verified" and back<at<t["return"]
                     for at,op,reply in trace["events"]),"Rust confirmation")
    else:ends=[t["return"]]
    check(len(formats)==len(ends),"missed output")
    for start,end in zip(formats,ends):
        samples=[row for row in t["rows"] if start+1_300_000<row[0]<end]
        check(len(samples)>=12 and len({row[-1] for row in samples})==1 and
              all(row[1:5]==[codec,hz,"HDMI_PORT1","1"] and row[7:10]==["0","On","0"] for row in samples),
              "unsteady playback")
    return dict(tag=tag,codec=codec,rate=hz,channels=ch,callbacks=len(accept),driver=t["instance"])
if __name__=="__main__":
    ref,tag,*probes=sys.argv[1:]
    trace=owner(tag,ref)
    print(tag,trace["calls"],"released")
    for test in probes:print(validate(test,ref,trace,get("fed-"+tag)))
