"""C5 rapid returns and same-session transitions. Offline only."""
from verify_reopen import *
from timing_owner import repaired
from timing_return_tv import arc_path
from verify_dwell import held
from verify_mixed import mixed

def menu_stats(owner):
    data=owner["core"]["resident"]
    q=data["menu_timing"]
    check(q and all(prev<=sent<=reply<=used and used-prev<(5000000 if retry else 4000000)
        and (not retry or used-sent<4000000) for prev,sent,reply,used,p,port,retry in q),"expired menu")
    switches=[(round((sent-prev)/1e6,3),round((used-sent)/1e6,3),round((used-prev)/1e6,3),bool(retry))
              for prev,sent,reply,used,p,port,retry in q if p=="1" and port=="3"]
    return dict(menu_samples=len(q),max_age=round(max(v[3]-v[0] for v in q)/1e6,3),launches=switches,
                retries=sum(int(v[6]) for v in q))

def observed_activation(owner,t,b,callback,on):
    c=owner["core"]
    check(t["path"]=="earc" and t["return"]>max(on,callback)+4500000,"recovery interval")
    # Multiple data sources are independent. The output-format callback can
    # precede the first physical On read. Require positive hardware evidence.
    candidates=[w for w in c["optical_counters"] if b<w.get("candidate",0)<t["return"]]
    route=[p for u,p,d in t["port_state"] if max(on,callback)+1600000<u<t["return"]]
    check(len(route)>=5 and all(arc_path(p) and p[2][3]=="Pass-Through" and p[3][0]=="On" for p in route),
          "physical pass-through")
    if not candidates:
        # The supervisor and independent observer sample at different times.
        # In this ordering the supervisor has already closed the Off window.
        w,=[z for z in c["optical_counters"] if b<z["start"]<callback]
        active=next(z[0] for z in c["samples"] if w["start"]<z[0] and z[8:10]==["On","0"])
        accepted=next(time_of(l) for l in c["log"] if time_of(l)>b and "hd status codec=" in l and "accepted" in l)
        check(active<=w["last"]<accepted<=callback and abs(active-on)<550000 and
              all(v[-1]==w["changes"][0][1][-1] for _,v in w["changes"]) and
              w["checked_output"][0]==callback and w["checked_output"][2:]==t["final"][1:3] and
              not any(z.get("rejected") for z in c["optical_counters"]),"no confirmation")
        return
    w,=candidates
    a,armed,back,count,identity=w["arm"]
    first=w["candidate"]
    active=w["hardware_on"]
    rate="192000" if t["codec"]=="DTS_HD" else "48000"
    output,done,codec,hz=w["checked_output"]
    check(b<first and back<a<=armed<=first<=active<=done and
          first-a<=1500000 and first-armed<=1100000 and 1400000<first-back<8300000 and
          active-first<800000 and abs(active-on)<550000 and done<t["return"] and
          output==callback and abs(output-first)<800000 and [codec,hz]==w["clocked"]==[t["codec"],rate]
          and identity==t["instance"] and min(map(int,w["clock_pair"]))>0 and arc_path(w["initial_ports"])
          and all(v[3]==count+int(u>=first) for u,v in w["changes"])
          and not w.get("rejected"),"activation timing")
    events=c["resident"]["edid_events"]
    confirms=[(u,v) for u,k,v in events if k=="eARC status verified" and b<u<t["return"]]
    check(len(confirms)==1 and confirms[0][1][:2]==[first,active] and
          confirms[0][1][3]==[codec,rate] and active<=confirms[0][0]<=done and
          any(k=="source already active" and u>=done and v==[codec,rate] for u,k,v in events),
          "no confirmed early handover")

def rapid(n,tag,wait):
    r=cleanup(n,repaired)
    result=return_stats("time-"+tag,wait,r,activation_check=observed_activation)
    t=get("fed-time-"+tag)["tv"]
    check(not t["errors"] and t["final"][7:10]==["0","On","0"] and result["updates"]==0,"return failure")
    nhk(get("timing-nhk-"+str(n)))
    candidate=next((w for w in r["core"]["optical_counters"] if w.get("candidate")),None)
    if candidate:
        result.update(hardware_lag_ms=round((candidate["hardware_on"]-candidate["candidate"])/1000,2),
            first_flag=candidate["initial_ports"][3][0])
    return dict(result,**menu_stats(r))

def switches(n,suffix=""):
    r=cleanup(n,repaired)
    c=r["core"]
    speaker=held("speaker"+suffix,r,prefix="time-")
    optical=held("optical"+suffix,r,prefix="time-")
    series=mixed("time-mixed"+suffix,r,prior=4)
    tests=[get("fed-time-"+s+suffix) for s in ("speaker","optical","mixed")]
    check(speaker["driver"]==optical["driver"]==series["driver"] and c["resident"]["same_instance"]
          and len(c["optical_counters"])==2 and not c.get("stop_clock"),"not one clean session")
    menu=c["resident"]["menu_timing"]
    timings=[]
    for i,test in enumerate(tests):
        tv=test["tv"]
        nhk(test["nhk"])
        check(tv["signal"][0][2]==i*2 and tv["instance"]==series["driver"] and
              (i==0 or tv["switch"]>tests[i-1]["tv"]["return"]+4000000),"wrong order")
        launch=next(row for row in menu if tv["switch"]<=row[3]<tv["return"] and row[5]=="3")
        back=next(row for row in menu if row[3]>=tv["return"] and row[5]=="1")
        check(launch[3]-tv["switch"]<4800000 and back[3]-tv["return"]<5200000,"unconfirmed input")
        timings.append(dict(after_request=round((launch[3]-tv["switch"])/1e6,3),
                            dispatch_age=round((launch[1]-launch[0])/1e6,3),
                            data_age=round((launch[3]-launch[0])/1e6,3),retry=launch[6]))
    nhk(r["nhk"])
    return dict(speaker=speaker,optical=optical,mixed=series,inputs=timings,**menu_stats(r))

def restored():
    before,after=[normal(get("timing-"+k)) for k in ("pre","restored")]
    check(all(before[k]==after[k] for k in ("profile","ports","edid","services","cache","menu","absent","front"))
          and after["front"]=="com.webos.app.hdmi1" and after["absent"] and before["row"][1:12]==after["row"][1:12]
          and after["row"][8:10]==["On","0"] and after["link"][:2]==["1","1"] and
          min(map(int,after["link"][2:]))>0,"C5 state")
    for tag in ("pre","restored"):
        pc=get("fedora-buds-timing-"+tag)
        check(pc["digest"]==STOCK and pc["edid"]==before["ports"][2],"display readback")
    first=get("health-timing-pre")
    a,b=[get("health-timing-"+tag) for tag in ("restore","verified")]
    elapsed=(b["clock"]-a["clock"])/1e6
    check(elapsed>=20 and a["row"][-1]==b["row"][-1] and all(
          h["services"]==first["services"] and h["audiod.service"]==first["audiod.service"] and
          h["ram_clear"] and h["removed"] and not h["faults"] and h["row"][1:12]==before["row"][1:12]
          for h in (a,b)),"final health")
    nhk(get("timing-nhk-restored"))
    h=get("fed-opt-timeback0")
    t=h["tv"]
    nhk(h["nhk"])
    check(not any((h["errors"],h["exit"],t["guard"],t["errors"],t["menu_owner"],t["instance"])) and
          t["codec"]=="PCM" and t["options_before"]==t["options_after"] and t["path"]=="speaker","history")
    orig,now=[get("buds-read-"+k) for k in ("dwellfinal","timing-restored")]
    check(all(orig[k]==now[k] for k in ("menu","com.webos.service.audio_getSoundOutput")) and
          not now["getPairedDevices"]["count"] and not now["getConnectedDevice"]["connected"],"last output")
    n=read(CUE,"mat-nhk-stock-49")
    check(n["state"]==BASE and n["moving"] and n["onn"]["hdmi"]=="stock" and
          n["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK PCM")
    return dict(health_seconds=round(elapsed,3),moving=True)

CASES=[(33,"ma05",500),(34,"ma2",2000),(35,"core05",500),(36,"core2",2000)]
if __name__=="__main__":
    quick=[rapid(*case) for case in CASES]
    check(all(x["early"] for x in quick) and
          {x["codec"] for x in quick if x.get("first_flag")=="Off"}=={"DTS","DTS_HD"} and
          any(x["retries"] for x in quick),"race coverage")
    print(json.dumps(dict(rapid=quick,holds=switches(37),final=restored())))
