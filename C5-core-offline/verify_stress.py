"""Validate recorded HDMI 3 sessions. No calls to the devices."""
from verify_reopen import *
from verify_mixed import mixed
from verify_rapid import quick
from verify_dwell import held
from buds_owner import assemble_buds
from buds_audio_probe import listen,audible
from buds_tone import chirp,PROFILES
from verify_fedora import SINK

def listening(tag,codec,n=None):
    r=get("fed-chirp-"+tag)
    t=r["tv"]
    f=r["fed"]
    pcm=codec=="PCM"
    hd=codec=="DTS_HD"
    count=int(not pcm)
    hz="192000" if hd else "48000"
    edid=PROFILES["speaker"][count]
    check(r.get("allow_buds") and not any((r["errors"],r["exit"],f["stderr"],f["exit"],t["errors"],
          t["guard"],t["menu_owner"])) and t["options_before"]==t["options_after"]
          and t["front"]=="com.webos.app.hdmi3" and t["codec"]==codec and
          t["restored"][1:12]==get("fast-pre")["row"][1:12] and
          t["profile3"]==[TRIAL if n else STOCK,t["instance"],count] and
          r["source"]==checked(audible(codec)) and r["code"]==checked(listen(codec)),"listening "+tag)
    nhk(r["nhk"])
    records=f["events"]
    check([k for k,v in records if k!="sample"]==["ready","done","permit","ready","done"],"source sequence")
    ready=[v for k,v in records if k=="ready"]
    check([v[4] for v in ready]==[TRIAL if n else STOCK,edid] and all(v[0]==codec and
          v[5]==checked(chirp(codec)) and v[3]==[4 if pcm else 6,130,0,14 if hd else 2] for v in ready),
          "source format")
    done=[v for k,v in records if k=="done"]
    check(all(v[0]==0 and v[2:]==[[4,130,0,2],"closed",SINK,""] for v in done) and
          done[1][1]>=100 and len([v for k,v in records if k=="sample" and v[1] and v[2]==edid])>=5,
          "source after output change")
    ev={k:u for u,k,v in t["events"]}
    a,b=ev["target"],ev["return"]
    bt=[(u,v) for u,k,v in t["events"] if k=="bluetooth"]
    check(all(v[0]["valid"] and v[0]["a2dp"] and v[0]["source"] and
          v[1:]==["bt_soundbar",["Off","1"]] for u,v in bt),"Buds identity and route")
    live=[z for z in t["signal"] if a<z[0]<b and z[2:7]==[count,edid,"None","1","1"] and
          min(map(int,z[7:9]))>0 and z[9:]==[codec,hz] and any(abs(u-z[0])<460000 and v[0]["playing"] for u,v in bt)]
    check(len(live)>=7 and live[6][0]-live[0][0]<2800000,"live audio overlap")
    rows=[z for z in t["rows"] if a<z[0]<b and z[1:5]==[codec,hz,"HDMI_PORT1","1"]]
    check(len(rows)>10 and all(z[7:10]==[str(count),"Off","1"] for z in rows)
          and all(z[1]==t["instance"] for z in t["signal"]),"decoder mute / instance")
    if n:
        owner=cleanup(n,assemble_buds)
        w,=owner["core"]["optical_counters"]
        check(w["samples"]>240 and "rejected" not in w and {v[-1] for u,v in w["changes"]}=={1} and
              owner["core"]["driver"]["counters"]["hd_status_accepts"]==1 and
              any("eARC Output Format : 1, "+hz in l and time_of(l)<a for l in t["out"]) and
              not any("eARC Output Format : 1," in l and a<time_of(l)<b for l in t["out"]),
              "new off-route acceptance")
    return dict(codec=codec,muted=bool(count),live_samples=len(live),decoder_samples=len(rows),
                source_seconds=round(done[-1][1]*.032,3))

def changed(n,trial,interrupted):
    r=cleanup(n,extended,("stale menu",))
    x=get("fed-"+interrupted)
    check(x["tv"]["errors"]==["controller stopped"] and not x["tv"]["guard"] and
          not x["tv"].get("events") and not x["errors"],"precautionary stop")
    nhk(x["nhk"])
    nhk(r["nhk"])
    return held(trial,r)

def suites():
    results=quick()
    results["control"]=return_stats("fast-earcma45",4500,cleanup(29,fast))
    results["holds"]=[changed(26,"speaker1","hold-optical1"),changed(27,"optical2","mixed1"),
                      held("buds1",cleanup(30,extended))]
    for name in ("speaker","optical","buds"):
        block=get("fedora-buds-"+name+"hold")
        check(block["digest"]==PROFILES["speaker"][1] and all(any(line.endswith(text) for line in block["eld"])
              for text in ("] DTS-HD","] DTS")),"off-route capabilities")
    results["mixed"]=mixed("mixed2",cleanup(28,extended))
    results["listening"]=[listening("pcm2","PCM"),listening("core1","DTS",31),listening("ma1","DTS_HD",32)]
    return results

def restored():
    baseline,final=[normal(get("fast-"+tag)) for tag in ("pre","final")]
    check(all(baseline[k]==final[k] for k in baseline if k not in ("clock","utc","row")) and
          baseline["row"][1:]==final["row"][1:] and final["absent"] and
          final["front"]=="com.webos.app.hdmi1" and final["row"][8:10]==["On","0"] and
          min(map(int,final["link"][2:]))>0,"TV baseline")
    for tag in ("pre","final"):
        pc=get("fedora-buds-fast-"+tag)
        check(pc["digest"]==STOCK and pc["edid"]==final["ports"][2],"Fedora EDID")
    orig,pre,pair,now=[get("buds-read-"+k) for k in ("restored","dwellpre","dwellpaired","dwellfinal")]
    removal=get("buds-finish2")
    check(pre["getPairedDevices"]["count"]==0 and pair["id"]==get("buds-read-pair2")["id"] and
          pair["a2dp"]["playing"] and removal["removed"] and removal["remote"] and not removal["paired"] and
          not removal["count"] and not now["getConnectedDevice"]["connected"] and
          not now["getPairedDevices"]["count"] and not any(m and p for m,p,*_ in now["device/getStatus"]) and
          all(now[k]==orig[k] for k in ("menu","com.webos.service.audio_getSoundOutput")),"pair or output history")
    h=get("fed-opt-dwellback0")
    t=h["tv"]
    nhk(h["nhk"])
    check(not any((h["errors"],h["exit"],t["guard"],t["errors"],t["menu_owner"],t["instance"])) and
          t["codec"]=="PCM" and t["options_before"]==t["options_after"] and t["path"]=="speaker","history switch")
    x,y=[get("health-fast-"+k) for k in ("end","stable")]
    elapsed=(y["clock"]-x["clock"])/1e6
    check(elapsed>=20 and x["audiod.service"]==y["audiod.service"] and all(
          z["row"][1:]==baseline["row"][1:] and z["removed"] and z["ram_clear"] and
          not z["faults"] and z["services"]==baseline["services"] and "NRestarts=0" in z["audiod.service"]
          for z in (x,y)),"stock audio health")
    n=read(CUE,"mat-nhk-stock-47")
    check(n["state"]==BASE and n["moving"] and n["onn"]["hdmi"]=="stock" and
          n["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK")
    return dict(pcm_seconds=round(elapsed,3),pairings=removal["count"],nhk=n["moving"])

if __name__=="__main__":
    print(json.dumps(dict(suites(),restored=restored())))
