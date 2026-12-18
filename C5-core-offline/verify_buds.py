"""Offline replay of the C5 and Fedora Bluetooth round trips. No device access."""
from buds_owner import assemble_buds,control
from buds_probe import player,monitor
from verify_fedora import get,check,nhk,STOCK,TRIAL,BASE,CUE,read,profile
from verify_display import players,compare
from verify_join import session
from verify_options import normal
from verify_renew import time_of
from fedora_probe import checked
from option_resident import OPT
import json

def trial(owner,tag,codec,count):
    r=get("fed-bt-"+tag)
    t=r["tv"]
    hd=codec=="DTS_HD"
    hz,ch=("192000","8") if hd else ("48000","2")
    check(r["code"]==checked(monitor(codec)) and r["source"]==checked(player(codec)) and
          not any((r["errors"],r["exit"],t["guard"],t["menu_owner"],t["errors"])) and
          t["codec"]==codec and t["path"]=="buds" and t["front"]=="com.webos.app.hdmi3","program/route "+tag)
    nhk(r["nhk"])
    players(r,codec,[TRIAL,TRIAL])
    compare(t["before"],t["after"])
    check(t["before"]["menu"]==get("buds-pre")["menu"] and t["options_after"]==t["options_before"] and
          t["restored"][1:12]==get("buds-pre")["row"][1:12] and t["hdmi_menu"]["settings"]["uhdDeepColor"]=="4k",
          "original mode")
    ev={k:(u,v) for u,k,v in t["events"]}
    a=ev["request"][0]
    b=ev["return_reply"][0]
    check(ev["request"][1]==ev["target"][1]["soundOutput"]=="bt_soundbar" and ev["reply"][1] and
          ev["return"][1]=="external_arc" and ev["return_reply"][1] and ev["settled"][1]==t["options_before"]
          and not ev["headphones"][1]["playing"] and not ev["idle"][1]["playing"],"menu "+tag)
    check((ev["connect"][1] and not ev["headphones"][1]["a2dp"]) if hd else
          "connect" not in ev and ev["headphones"][1]["a2dp"],"fresh or idle connection")
    readings=[(u,v) for u,k,v in t["events"] if k=="bluetooth"]
    check(len(readings)>=4 and all(a<u<b and route=="bt_soundbar" and out==["Off","1"] and
        all(x[k] for k in ("source","playing","a2dp","valid")) and x["kind"]=="bt_audio" and not x["pending"]
        for u,(x,route,out) in readings),"A2DP or ARC status")
    check(any(a<u<b and p[2][:3]==["0","0","1"] and p[3][0]=="Off" and d[2]==OPT
              for u,p,d in t["port_state"]),"ARC did not disconnect")
    num=t["instance"]
    check(num and t["profile3"]==[TRIAL,num,count+2] and all(z[1]==num for z in t["signal"]),"driver or count")
    before,after=[time_of(l) for l in t["out"] if "eARC Output Format : 1," in l]
    check(before<a<b<after and t["signal"][0][2]==count and all(
        z[2]==count+1 for z in t["signal"] if a<z[0]<b) and
        any(z[3:5]==[OPT,"None"] for z in t["signal"] if a<z[0]<b),"off-route acceptance")
    route=min(z[0] for z in t["rows"] if b<z[0]<after and z[8:10]==["On","0"])
    evs=[(u,k,v) for u,k,v in owner["core"]["resident"]["edid_events"] if a<u<t["return"]]
    suspend,=[v for u,k,v in evs if k=="option suspended"]
    sent,=[u for u,k,v in evs if k=="send"]
    ack,=[u for u,k,v in evs if k=="ack" and v=="buds"]
    joined,=[u for u,k,v in evs if k=="rejoined" and v==["buds",num,True,count+1]]
    check(suspend==["buds",["bt_soundbar","passThrough","on","bitstream"],count+1]
          and b<route<sent<=ack<joined<after and any(z[3]==STOCK and b<z[0]<sent for z in t["signal"]),
          "targeted update after eARC")
    w,=[w for w in owner["core"]["optical_counters"] if a<w["start"]<after]
    check(w["samples"]>50 and "rejected" not in w and {v[-1] for ts,v in w["changes"]}=={count+1},
          "driver accepted audio during Bluetooth")
    windows=[]
    for i,(at,end) in enumerate(((before,a),(after,t["return"]))):
        check(any(time_of(l)==at and l.endswith("eARC Output Format : 1, "+hz) for l in t["out"])
              and any(0<=time_of(l)-at<12000 and "ARC ??? "+ch+" ch" in l and hz+" Hz" in l for l in t["out"])
              and not any("eARC Output Format : 0," in l and at<time_of(l)<end for l in t["out"]),"format callback")
        rows=[v for v in t["rows"] if at+1250000<v[0]<end]
        sig=[v for v in t["signal"] if at+1250000<v[0]<end]
        check(len(rows)>12 and len({v[-1] for v in rows})==1 and all(
            v[1:5]==[codec,hz,"HDMI_PORT1","1"] and v[7:10]==["0","On","0"] for v in rows)
            and len(sig)>=3 and all(v[2:7]==[count+i+1,TRIAL,"eARC","1","1"] and min(map(int,v[7:9]))>0
            and v[9:]==[codec,hz] for v in sig),"unstable source or output "+tag)
        windows.append(len(rows))
    stale=[v for v in t["signal"] if b<v[0]<after and v[7:]==["0","0","DTS","0"]]
    tail=max(z[0] for prev,z in zip(t["rows"],t["rows"][1:]) if z[-1]!=prev[-1])
    return dict(driver=num,windows=windows,bluetooth_samples=len(readings),clockless_core=len(stale),
                stable_counter_seconds=round((t["rows"][-1][0]-tail)/1e6,3),
                seconds_to_earc=round((route-b)/1e6,3),seconds_to_output=round((after-b)/1e6,3))

def live():
    control()
    r=session(23)
    c=r["core"]
    check(r["session"]==checked(assemble_buds()[0]) and not any((r["errors"],c["errors"],r["exit"])) and
          r["base"]["before"]==r["end"]["final"]==get("buds-pre")["profile"] and r["end"]["restored"]
          and r["profile"]["temporary"]==profile(get("buds-pre")) and r["fed"]==STOCK and
          c["driver"]["counters"]["hd_status_accepts"]==4 and not c["driver"]["counters"]["app_overrides"],"stock rollback")
    nhk(r["nhk"])
    a=trial(r,"ma1","DTS_HD",0)
    b=trial(r,"core1","DTS",2)
    check(a["driver"]==b["driver"],"driver reload")
    return dict(ma=a,core=b)
def cleanup():
    baseline,final=[normal(get("buds-"+tag)) for tag in ("pre","restored")]
    check(all(baseline[k]==final[k] for k in ("profile","services","ports","edid","menu","front","cache","absent"))
          and final["absent"] and final["front"]=="com.webos.app.hdmi1" and
          final["row"][1:12]==baseline["row"][1:12] and final["link"][:2]==["1","1"]
          and min(map(int,final["link"][2:]))>0,"final HDMI state")
    for tag in ("pre","restored"):
        pc=get("fedora-buds-"+tag)
        check(pc["digest"]==STOCK and pc["edid"]==baseline["ports"][2],"Fedora capabilities")
    a,b=[get("dispmenu-buds-"+tag) for tag in ("pre","final")]
    check(a["ports"]==b["ports"] and b["ports"]["3"]["settings"]["uhdDeepColor"]=="4k" and
          a["icon"]["devices"]["settings"]==b["icon"]["devices"]["settings"] and
          all(a[k]["values"]==b[k]["values"] for k in ("other","picture","sound")),"display state")
    original,now=[get("buds-read-"+tag) for tag in ("source","restored")]
    done=get("buds-finish1")
    check(done["removed"] and not done["paired"] and done["remote"] and done["count"]==0 and
          not now["getConnectedDevice"]["connected"] and now["getPairedDevices"]["count"]==0 and
          not any(match and paired for match,paired,*_ in now["device/getStatus"]) and
          all(now[k]==original[k] for k in ("menu","getPairedDevices","com.webos.service.audio_getSoundOutput")),
          "pairing or route history")
    history=get("fed-opt-btback0")
    t=history["tv"]
    check(not any((t["instance"],t["guard"],t["menu_owner"],t["errors"],history["exit"],history["errors"])) and
          t["codec"]=="PCM" and t["options_before"]==t["options_after"] and t["path"]=="speaker","history")
    compare(t["before"],t["after"])
    nhk(history["nhk"])
    n=read(CUE,"mat-nhk-stock-46")
    check(n["state"]==BASE and n["moving"] and n["onn"]["hdmi"]=="stock" and
          n["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"final NHK")
    left,right=[get("health-buds-"+tag) for tag in ("restore","stable")]
    seconds=(right["clock"]-left["clock"])/1e6
    check(seconds>=20 and left["row"][-1]==right["row"][-1] and all(
          h["removed"] and h["ram_clear"] and h["services"]==baseline["services"] and
          h["row"][1:12]==baseline["row"][1:12] and not h["faults"] and
          "NRestarts=0" in h["audiod.service"] and h["audiod.service"]==get("health-buds-end")["audiod.service"]
          for h in (left,right)),"final PCM")
    return dict(paired=now["getPairedDevices"]["count"],pcm_seconds=round(seconds,3),history_restored=True)

if __name__=="__main__":print(json.dumps(dict(live(),restored=cleanup())))
