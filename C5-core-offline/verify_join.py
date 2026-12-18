"""Offline verification of actual C5 residency, HDMI recovery and stock cleanup."""
import json
from verify_cables import get,verify_stock,check,edge,windows,nhk,STOCK,TRIAL
from join_resident import build_join,native_profile
from join_probe import join_monitor
from fedora_probe import checked
from cue_video import OUT

def session(n):
    r=get("fed-auto"+str(n))
    c=r["core"]
    d=c["driver"]
    app=c["resident"]
    check(not c.get("log_error") and not app.get("fault") and app["driver_log_checks"]>0 and
          app["same_instance"] and all(d[k] for k in ("removed","unloaded","restored","ram_clear"))
          and d["flags"]==d["flags_after"] and r["end"]["model_restored"] and not r["end"]["alarm"],"owner")
    return r

def recovered(tag,n,port,kind,codes):
    x=get("cable-"+tag)
    r=session(n)
    c=r["core"]
    check(not c["errors"] and not x["errors"] and not x["home"][0] and
          x["test"]==kind and x["owner"]=="auto"+str(n) and
          checked(join_monitor(kind))==x["observer"],"trial")
    lost,back=edge(x,port-1)
    sig=x["ready"][1]
    events=c["resident"]["edid_events"]
    done,=[ts for ts,k,v in events if k=="rejoined" and v==[kind,sig,False,1]]
    confirm,=[ts for ts,k,v in x["lab"] if k=="operator confirmed"]
    check(lost<back<confirm<done and x["verified"]==[kind,sig,False,1] and
          not any(k=="send" for t,k,v in events if lost<=t<=done),"unconfirmed or redundant update")
    check(all(z[4:]==[sig,1] for z in x["rows"] if lost<=z[0][0]<=done) and x["home"][3]==sig,
          "activity or driver change in gap")
    check(x["rows"][-1][5]==len(codes),"acceptance count")
    if port==3:
        check(any(lost<s[0]<back and s[1]=="com.webos.app.home" for s in x["signal"]) and
              any(k=="switch pending" and v[0]=="" for t,k,v in events) and
              any(t>confirm and k=="select HDMI 3" for t,k,v in x["lab"]),"Home return")
        nhk(x["nhk"])
    else:
        check(checked(build_join()[0])==r["session"],"current supervisor")
        check(any(lost<t<back and k=="idle" and v[1][0]=="tv_speaker" for t,k,v in events)
              and any(t>confirm and k=="restore ARC" for t,k,v in x["lab"])
              and any(t>confirm and k=="LG regenerated DTS" for t,k,v in events),"receiver restoration")
        before=get("join-read-live1")["ctrl"]
        now=get("join-read-live2")
        check(now["identity"]==sig and now["ctrl"]["templates"]==before["templates"]
              and now["ctrl"]["ports"]==native_profile(get("join-pre"))["NATIVE_PORTS"],"templates")
        w,=c["optical_counters"]
        check(w["samples"]>1000 and all(v[3]==1 for t,v in w["changes"]) and
              all(t<lost for t,v in w["changes"][1:]),"acceptance during sink loss")
        check(r["end"]["templates_reset"][1:]==[True,0],"template reset")
    return dict(instance=sig,out_s=round((back-lost)/1e6,2),confirmed_to_verified_s=round((done-confirm)/1e6,2),
                outputs=windows(x,codes,source_lost_at_unplug=port==2))

def verify():
    base=get("join-pre")
    verify_stock(base,["join3-back","join-clean1","join-final"])
    end=get("join-final")
    for x in (end,base):x["edid"]["data"].sort(key=lambda p:p["inputPort"])
    check(end["edid"]==base["edid"],"webOS control records")
    check(get("fedora-join-final")["edid"]==base["ports"][2] and
          get("fedora-join-final")["digest"]==STOCK,"source EDID")
    s=get("cable-selection-recovered")
    check(s["guard"]==0 and s["final"]["profile"]==base["profile"] and s["before"]==STOCK,"cache refresh")
    check(session(13)["core"]["errors"]==["unexpected settings while disconnected"],"first attempt")
    check(not get("fed-auto15")["end"]["updated"],"preflight")
    nh=json.loads((OUT/"mat-nhk-stock-40.json").read_text())
    check(nh["state"]["app"]=="NHK" and nh["moving"] and nh["onn"]["hdmi"]=="stock"
          and nh["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"Onn")
    pair=[get("health-join-"+t) for t in ("end","stable")]
    for x in pair:
        check(x["services"]==base["services"] and x["removed"] and x["ram_clear"] and not x["faults"] and
              x["audiod.service"]==get("health-cable-stable")["audiod.service"] and
              "NRestarts=0" in x["audiod.service"] and x["row"][1:12]==base["row"][1:12],"final health")
    check(pair[0]["row"][-1]==pair[1]["row"][-1],"PCM health")
    hd="DTS_HD"
    return dict(hdmi3=recovered("join3b",14,3,"active",[hd,hd,"DTS"]),
                orei=recovered("join2c",16,2,"orei",[hd,hd,"DTS",hd]),
                stable_s=round((pair[1]["clock"]-pair[0]["clock"])/1e6,2))
if __name__=="__main__":print(json.dumps(verify()))
