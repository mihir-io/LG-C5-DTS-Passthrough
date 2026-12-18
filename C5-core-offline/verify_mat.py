"""Offline validation of the saved TrueHD 30-second switch comparisons."""
from datetime import datetime
from pathlib import Path
import json,sys,re
ROOT=Path(__file__).resolve().parent

def check(ok,why):
    if not ok:raise ValueError(why)

def stats(item,away=2):
    t=item["tv"]
    mode=t["condition"]
    on=mode in ("loaded","isolated")
    profile="trial" if mode in ("profile","loaded","per-input") else "stock"
    check(away==2 or (away==3 and mode=="per-input"),"secondary input")
    check(not item["errors"] and not t["errors"] and not t["faults"],"device or recording errors")
    check(t["back"] and t["final"] and t["driver_after"]==on,"return to HDMI 1 and driver check")
    requests=[(tm,n) for tm,kind,n in t["events"] if kind=="request"]
    check([n for _,n in requests]==[away,1],"expected switch requests")
    left,back=[tm for tm,_ in requests]
    check(abs(back-left-30000000)<150000,"30 second interval")
    front=[(tm,x) for tm,k,x in t["events"] if k=="foreground"]
    check(front[0][1]==front[-1][1]=="com.webos.app.hdmi1" and
          any(left<tm<back and app=="com.webos.app.hdmi"+str(away) for tm,app in front),"actual input")
    mon=t["monitor"]
    ids={s[1] for s in mon}
    check(len(mon)>=35 and len(ids)==1 and ((None not in ids)==on) and
          mon[0][0]<left and mon[-1][0]>back+10000000,"driver observation")
    def mat(x):return x[1:6]==["MAT","192000","HDMI_PORT3","1","TRUEHD"]
    def output(x):return mat(x) and x[7:11]==["0","On","0","6"]
    rows=t["rows"]
    check(len(rows)>145 and all(0<y[0]-x[0]<2000000 for x,y in zip(rows,rows[1:])),"TV sample gap")
    check(all(output(x) for x in [x for x in rows if x[0]<left][-4:]),"initial TrueHD")
    if away==2:
        check(any(left<x[0]<back and x[1]=="NO_AUDIO" and x[4]=="0" for x in rows),"absence during switch")
    else:
        check(any(left<x[0]<back and (x[3]=="HDMI_PORT1" or x[4]=="0") for x in rows),"left HDMI 1 audio")
    tail=[x for x in rows if x[0]>=back]
    check(tail[-1][0]-back>11500000,"short observation")
    def first(predicate):
        return next((round((x[0]-back)/1e6,3) for x in tail if predicate(x)),None)
    confirmed=[tm for tm,line in t["outputs"] if tm>=back and re.search(r"eARC Output Format\s*:\s*1,\s*192000",line)]
    # The TV can request 192 kHz for an intermediate E-AC-3 output too.
    # Use the explicit MAT status for the TrueHD recovery time.
    events=[tm for tm,line in t["outputs"] if tm>=back and re.search(r"ARC mat 8 ch .*192000 Hz",line,re.I)]
    stable=[x for x in tail if x[0]-back>=2500000]
    output_ok=bool(stable) and all(output(x) for x in stable)
    underflows=int(stable[-1][-1])-int(stable[0][-1]) if stable else None
    onn=item["onn"]
    times=[datetime.fromisoformat(x["utc"]).timestamp() for x in onn]
    check(len(times)>25 and times[-1]-times[0]>=42 and
          all(0<b-a<3 for a,b in zip(times,times[1:])),"source coverage")
    source_ok=all(v["plex"] and v["state"]=="PLAYING" and v["hdmi"]==profile and v["active"]==1
                  and len(v["outputs"])==1 and v["outputs"][0][:2]==["DOLBY_TRUEHD","48000"] for v in onn)
    return dict(condition=mode,handoff_s=round((back-left)/1e6,3),source_samples=len(onn),tv_samples=len(rows),
        paused=sum(s["state"]=="PAUSED" for s in onn),truehd_output=sum(len(s["outputs"])==1 and
                    s["outputs"][0][0]=="DOLBY_TRUEHD" for s in onn),
        direct_truehd=source_ok,mat_s=first(mat),output_s=first(output),hdmi_audio_returned=any(x[0]>back and
        x[2:]==["1","MAT","192000"] for x in mon),earc_selection_s=round((confirmed[0]-back)/1e6,3) if confirmed else None,
        earc_mat_s=round((events[0]-back)/1e6,3) if events else None,
        stable=output_ok,underflows_after_settling=underflows,last=tail[-1][1:])

def verify(e):
    orig=e["before"]
    post=e["after"]
    check(orig["before"]==post["before"] and orig["input"]==post["input"] and post["identical"]
          and post["ram_clear"] and post["absent"],"C5 restoration")
    check(orig["onn"]==dict(app="NHK",started=1,mode="3",formats="5,6,14")
          and all(post["onn"][k]==orig["onn"][k] for k in ("app","formats","mode")),"Onn restoration")
    check(e["menu_start"]["menu"]==e["menu_end"]["menu"] and not e["menu_end"]["driver"],"sound settings")
    check(post["row"][1:6]==["NO_AUDIO","0","HDMI_PORT3","1","PCM"] and
          post["row"][8:10]==["On","0"],"post-unload signal loss")
    for key,loaded in (("live",True),("removed",False)):
        status=e[key]
        first,last=status["samples"]
        check(status["loaded"]==loaded and status["flags"]==orig["flags"] and
              all(x["hdmi"]["AudioData"]=="0" and x["hdmi"]["HDMIConnected"]=="1" and
                  x["hdmi"]["Codec"]=="NO_AUDIO" and x["row"][8:10]==["On","0"]
                  for x in (first,last)) and int(last["row"][-1])>int(first["row"][-1]),"HDMI audio loss "+key)
    live=e["playing"]
    check(live["frames"][1]>live["frames"][0]>0 and live["before"]["position"]<live["after"]["position"]
          and all(x["active"]==1 and x["state"]=="PLAYING" and x["outputs"][0][0]=="DOLBY_TRUEHD"
                  for x in (live["before"],live["after"])),"source resumed")
    results=[]
    for key in ("stock","profile","loaded"):
        t=e["switches"][key]
        r=stats(t)
        check(key==r["condition"],"condition mislabelled")
        print(json.dumps(r))
        results.append(r)
        n=e["nhk"][key]
        check(n["moving"] and 0<n["frames"][0]<n["frames"][1] and n["state"]==orig["onn"],"NHK between runs")
        if key=="stock":continue
        run=e["sessions"][key]
        c=run["core"]
        errors=[] if key=="profile" else ["no stable unmuted PCM"]
        check(run["condition"]==key and run["session"]==orig["profile_session" if key=="profile" else "session"]
              and run["confirmed_tail"] and c["source_done"] and c["errors"]==errors and run["errors"]==["C5 "+s for s in errors] and
              run["clean"] and run["hdmi_back"] and run["after"]==orig["onn"] and run["end"]["restored"]
              and run["end"]["returned"] and run["base"]["before"]==run["end"]["final"]==orig["before"]
              and run["profile"]["temporary"]["config"]=="TrueHD+dts","session control or rollback")
        if key=="profile":
            check(c["absent"] and "driver" not in c,"driver in profile control")
            continue
        d=c["driver"]
        check(c["resident"]["same_instance"] and "fault" not in c["resident"] and "stop_clock" not in c
              and d["window"]<t["tv"]["start"]<t["tv"]["end"]<d["stopped_us"] and
              all(d[i] for i in ("active","ready","restored","unloaded","removed","ram_clear","requested"))
              and d["flags"]==d["flags_after"] and "stop_requested" in run,"driver continuity and removal")
        health=c["resident"]["health"]
        check(health[0][0]<t["tv"]["start"] and health[-1][0]>t["tv"]["end"] and
              all(v[1:]==[0,0,0] for v in health),"DTS counters")
        back=next(tm for tm,k,n in t["tv"]["events"] if k=="request" and n==1)
        loss=[s for s in c["samples"] if s[0]>back]
        check(loss[-1][0]-back>45000000 and all(s[1]=="NO_AUDIO" for s in loss),"sustained loss")
        print("DTS counters zero across",len(health),"samples. No HDMI input for",
              round((loss[-1][0]-back)/1e6,2),"seconds through cleanup.")
        later=e["idle"]
        check(not later["driver"] and later["menu"]==e["menu_start"]["menu"]
              and later["state"][0]-d["stopped_us"]>540000000 and
              later["state"][1:6]==["NO_AUDIO","0","HDMI_PORT3","1","PCM"]
              and int(later["state"][-1])>int(post["row"][-1]) and e["idle_nhk"]["moving"]
              and e["idle_nhk"]["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],
              "persistent loss after return to stock")
    again=stats(e["repeat"])
    print("Second control",again)
    check(e["sessions"]["profile"]["profile"]["temporary"]==
          e["sessions"]["loaded"]["profile"]["temporary"],"profile mismatch")
    stock,profile,loaded=results
    check(stock["stable"] and stock["direct_truehd"] and profile["stable"] and
          all(x["earc_mat_s"] is not None and x["hdmi_audio_returned"] for x in (stock,profile,again))
          and not again["stable"] and again["last"][0]=="MAT" and loaded["mat_s"] is None
          and loaded["earc_mat_s"] is None and not loaded["hdmi_audio_returned"] and
          loaded["underflows_after_settling"]>0,"recorded comparison")
    print("Configuration restored. Stock HDMI audio still absent after removal.")
    if "recovery" in e:
        b=e["recovery"]
        check(b["before"]==orig["before"] and b["identical"] and b["input"]==orig["input"]
              and b["absent"] and b["ram_clear"] and b["onn"]==orig["onn"]
              and len(b["pcm"])==3 and len({v["underflow"] for v in b["pcm"]})==1 and
              all(v["row"][1:12]==["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]
                  for v in b["pcm"]) and e["final_nhk"]["moving"] and
              e["final_menu"]["menu"]==e["menu_start"]["menu"],"PCM and NHK recovery")
        print("Independent stock PCM and moving NHK verified after recovery.")
    return results

if __name__=="__main__":
    if len(sys.argv)>1:
        for tag in sys.argv[1:]:
            check(re.fullmatch("(stock|profile|loaded|isolated)-[0-9][0-9]",tag),"record")
            print(stats(json.loads((ROOT/"build"/"cue"/("switch-mat-"+tag+".json")).read_text())))
    else:verify(json.loads((ROOT/"truehd-comparison-live.json").read_text()))
