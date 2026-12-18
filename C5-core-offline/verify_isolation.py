"""Replay recorded HDMI comparisons and verify rollback. No device access."""
import json,sys
from datetime import datetime,timezone,timedelta
from pathlib import Path
from verify_mat import stats,check
HERE=Path(__file__).resolve().parent
OUT=HERE/"build"/"cue"
REPORT=HERE/"truehd-isolation.json"
ACTIONS=("input_starts","input_properties","calls_matched","overrides","format_changes",
         "mute_fixes","hd_status_accepts","hd_name_fixes","app_overrides","mix_clears")
PCM=["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]
BASE=dict(app="NHK",started=1,mode="3",formats="5,6,14")

def read(name):
    return json.loads((OUT/(name+".json")).read_text())

def signal(run,session):
    a=stats(run)
    t=run["tv"]
    post=next(x for x,k,v in t["events"] if k=="request" and v==1)
    link=[x[1:] for x in t["clock_samples"] if x[0]>post]
    check(len(link)>=9 and all(x[0]=="1" for x in link),"HDMI data coverage")
    good=sum(int(n)>0 and int(cts)>0 for _,n,cts in link)
    a.update(samples_with_clock=good,clock_samples=len(link))
    check(a["truehd_output"]==a["source_samples"],"direct format changed")
    stop=t["rows"][-1][0]
    recovered=a["last"][:5]==["MAT","192000","HDMI_PORT3","1","TRUEHD"] and a["last"][6:10]==["0","On","0","6"]
    if recovered:
        check(good and a["hdmi_audio_returned"] and a["earc_mat_s"] is not None,"end event")
    else:
        check(not good and not a["hdmi_audio_returned"] and a["earc_mat_s"] is None and
              a["last"][:5]==["NO_AUDIO","0","HDMI_PORT3","1","TRUEHD"] and
              a["underflows_after_settling"]>0,"mixed outcome")
    a["recovered"]=recovered
    if session is None:
        check(t["condition"]=="stock" and all(x[1] is None for x in t["monitor"]),"stock status")
        return a
    c=session["core"]
    monitor=c["resident"]
    check(c["samples"][0][0]<t["start"] and c["samples"][-1][0]>stop,"monitor duration")
    check(monitor["driver_log_checks"]>=len(c["samples"])-1 and
          any(x[2]=="2" for x in monitor["routes"]) and monitor["routes"][-1][2]=="1",
          "comparable polling")
    if "driver" in c:
        d=c["driver"]
        check(monitor["same_instance"] and all(d[k] for k in
            ("active","ready","requested","removed","restored","ram_clear")),"active and restored")
        detail=monitor["changes"]
        check(detail[0][0]<t["start"] and monitor["last_read"]>stop,"counters duration")
        check(all(all(x[k]==0 for k in ACTIONS) and not x["app_route"] and x["gate_open"] and
              x["mode"]==7 for _,x in detail),"DTS action during TrueHD")
        def snapshot(u):
            return [x for at,x in detail if at<=u][-1]
        a["seen"]={k:[snapshot(post)[k],snapshot(stop)[k]] for k in
                   ("calls_seen","hd_name_seen","hd_status_seen")}
    else:
        check(c["absent"] and monitor["control"] and not any(x[1] for x in t["monitor"]),
              "profile control contaminated")
    return a

def verify_records(db):
    baseline=db["baseline"]
    matches=baseline["before"]
    for tag,row in db["sessions"].items():
        check(row["base"]["absent"] and row["base"]["before"]==matches and row["active"],"baseline")
        core=row["core"]
        check(core["source_done"] and core["renewals"]>0,"source acknowledgement")
        if tag=="isolated-15":
            check(row["exit"]==0 and row["end"]["absent"] and row["end"]["same"],"standalone cleanup")
        else:
            kind=tag.split("-")[0]
            check(row["session"]==baseline["profile_session" if kind=="profile" else "session"],
                  "program mismatch")
            check(row["confirmed_tail"] and row["hdmi_back"] and row["clean"] and row["after"]==BASE
                  and row["player_exit"]==row["tv_exit"]==0,"Onn rollback")
            check(row["settings"]["formats"]=="5,6,7,8,14" and row["profile"]["temporary"]==
                  db["sessions"]["profile-11"]["profile"]["temporary"],"trial capabilities")
            end=row["end"]
            check(end["restored"] and end["returned"] and end["model_key_only"] and end["final"]==matches,
                  "HDMI profile cleanup")
    result={}
    for tag,run in db["switches"].items():
        session=db["sessions"].get(run["session"])
        s=signal(run,session)
        print(tag,"MAT",s["earc_mat_s"],"final",s["last"][0],"clock",
              str(s["samples_with_clock"])+"/"+str(s["clock_samples"]),s.get("seen",""))
        result[tag]=s
    for tag,s in db["stock"].items():
        check(s["absent"] and s["ram_clear"] and s["before"]==matches and s["identical"]
              and s["input"]==baseline["input"],"original settings "+tag)
        if "pcm" in s:
            check(s["onn"]==BASE and len(s["pcm"])==3 and
                  all(a["row"][1:12]==PCM for a in s["pcm"]) and len({a["underflow"] for a in s["pcm"]})==1,
                  "PCM after cleanup "+tag)
        else:
            check(s["row"][1]=="NO_AUDIO" and s["row"][5]=="PCM","missing stock signal "+tag)
    for tag,s in db["nhk"].items():
        check(s["state"]==BASE and s["moving"] and 0<s["frames"][0]<s["frames"][1] and
              s["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]] and
              s["onn"]["hdmi"]=="stock" and s["onn"]["active"]==1,"NHK source "+tag)
    # Require actual moving source frames, a continuing direct track and loss
    # of both clock values on the C5 during each failed comparison.
    for tag,observations in db["failed"].items():
        s=observations["source"]
        a,b=s["before"],s["after"]
        check(0<s["frames"][0]<s["frames"][1] and b["position"]>a["position"] and
              all(x["plex"] and x["state"]=="PLAYING" and x["active"]==1 and
                  x["outputs"]==[["DOLBY_TRUEHD","48000","0x0000013f"]] for x in (a,b)),
              "Plex after return "+tag)
        link=observations["tv"]
        check(link["loaded"]==tag.startswith("loaded") and not link["audio_faults"]
              and all(x["hdmi"]==dict(HDMIConnected="1",AudioData="0",Codec="NO_AUDIO",
                    SamplingRate="0",N="0",CTS="0") and x["row"][8:10]==["On","0"]
                  for x in link["samples"]),"C5 signal "+tag)
        menu=observations["rollback"]
        check(not menu["driver"] and menu["state"][1:3]==["NO_AUDIO","0"]
              and menu["menu"]["soundOutputDigital"]=="passThrough"
              and menu["menu"]["eArcSupport"]=="on" and menu["menu"]["soundOutput"]=="external_arc",
              "settings "+tag)
    return result

def records():
    tags=["profile-11","loaded-12","isolated-15","loaded-17","profile-19","profile-21","profile-22","profile-25"]
    sessions={k:read("dts-"+("" if k.startswith("isolated") else "mat")+k) for k in tags}
    switches={}
    for tag in ("profile-11","loaded-12","isolated-15","isolated-16","loaded-17","loaded-18","profile-19","profile-22","profile-23","stock-24","profile-25"):
        s=read("switch-mat-"+tag)
        s["session"]={"isolated-16":"isolated-15","loaded-18":"loaded-17","profile-23":"profile-22","stock-24":None}.get(tag,tag)
        switches[tag]=s
    checks={tag:read("isolate-"+tag) for tag in ("profile-11","recovery-13","stock-15","loaded-17","recovery-20","profile-21","profile-22","stock-24","post")}
    failed={}
    for tag in ("loaded-12","profile-19","profile-25"):
        n=tag[-2:]
        checks["before-reboot-"+n]=read("resident-stock-iso"+n)
        failed[tag]=dict(tv=read("resident-status-mat-live"+n),source=read("mat-live"+n),rollback=read("route-iso-after"+n))
    nhk={tag:read("mat-nhk-"+tag) for tag in ("profile-11","loaded-12","loaded-13","stock-15","loaded-17","profile-19","profile-20","profile-21","profile-22","stock-24","profile-25","profile-26")}
    db=dict(baseline=read("isolate-pre"),sessions=sessions,switches=switches,stock=checks,nhk=nhk,
            failed=failed)
    return db

def source_evidence(db):
    """Verify the Android side separately from physical HDMI or eARC delivery."""
    d=json.loads((HERE/"truehd-onn.json").read_text())
    def timestamp(when,zone=0):
        return datetime.fromisoformat(d["android_event_date"]+"T"+when).replace(
            tzinfo=timezone(timedelta(hours=zone)))
    for tag,key in (("profile-19","2673"),("profile-22","2821"),("stock-24","2858"),("profile-25","2895")):
        group=[s for s in d["tracks"] if s["kind"]=="track" and s["key"]==key]
        create,=[s for s in group if s["event#"]=="create"]
        thread=[s for s in d["tracks"] if s["kind"]=="thread" and s["key"]==create["threadId"]]
        check(create["flags"]=="AUDIO_OUTPUT_FLAG_DIRECT" and create["encoding"]=="AUDIO_FORMAT_DOLBY_TRUEHD"
              and any(s["event#"]=="createAudioPatch" and s.get("sink")=="HDMI" for s in thread)
              and any(s.get("hal.encoding")==create["encoding"] for s in thread),"direct HDMI route")
        start=[s for s in group if s["event#"]=="start"][-1]
        stop=[s for s in group if s["event#"]=="pause"][-1]
        first=timestamp(start["est"],-5)
        last=timestamp(stop["est"],-5)
        check(start["status#"]=="0" and start["state"]=="STATE_ACTIVE" and first<last,"resume")
        if tag in db["failed"]:
            source=db["failed"][tag]["source"]
            check(first < datetime.fromisoformat(source["before"]["utc"]) <
                  datetime.fromisoformat(source["after"]["utc"]) < last,"active in failure window")
        print(tag,"last active interval",(last-first).total_seconds(),"s")
    for begin,end in ((0,3),(10,13)):
        frames=d["alsa"][begin:end+1]
        left,right=timestamp(frames[0][0]),timestamp(frames[-1][0])
        check(all(y[1]==x[1]=="1" and int(y[3])-int(x[3])==256000 for x,y in zip(frames,frames[1:])),
              "ALSA cadence")
        ref=db["stock"]["before-reboot-25" if not begin else "post"]
        check(left<datetime.fromisoformat(ref["utc"])<right,"clock correlation")
        print("Onn ALSA",left.time(),round(768000/(right-left).total_seconds()),"frames/s")

def main():
    create=sys.argv[1:]==["--collect"]
    check(create or len(sys.argv)==1,"argument")
    db=records() if create else json.loads(REPORT.read_text())
    result=verify_records(db)
    source_evidence(db)
    control=db["sessions"]["profile-21"]
    check(control["core"]["absent"] and all(s[1]=="PCM" for s in control["core"]["samples"]) and
          all(s[2]=="1" for s in control["core"]["resident"]["routes"]),"setup without playback or switch")
    check(set(k for k,v in result.items() if not v["recovered"])==set(db["failed"]),"failure coverage")
    no_driver=("profile-21","profile-22","profile-25")
    check(all(db["sessions"][s]["core"]["absent"] and "driver" not in db["sessions"][s]["core"]
              for s in no_driver),"fresh boot used driver")
    check(db["stock"]["recovery-20"]["pcm"][-1]["row"][0] <
          db["sessions"]["profile-21"]["core"]["samples"][0][0] <
          db["stock"]["profile-21"]["pcm"][-1]["row"][0] <
          db["switches"]["profile-22"]["tv"]["start"] <
          db["switches"]["profile-23"]["tv"]["start"] <
          db["stock"]["profile-22"]["pcm"][-1]["row"][0] <
          db["switches"]["stock-24"]["tv"]["start"] <
          db["stock"]["stock-24"]["pcm"][-1]["row"][0] <
          db["switches"]["profile-25"]["tv"]["start"] <
          db["stock"]["before-reboot-25"]["row"][0],"sequence after clean boot")
    check(result["loaded-12"]["seen"]["hd_status_seen"]==[2,2] and
          result["profile-25"]["earc_selection_s"] and not result["profile-25"]["earc_mat_s"],
          "missing evidence at failure")
    if create:
        db["result"]=result
        with REPORT.open("x",encoding="utf8") as fp:json.dump(db,fp,separators=(",",":"))
    else:check(db["result"]==result,"stored measurements")
    print(len(result),"switches.",sum(s["recovered"] for s in result.values()),"automatic returns.")
    print("Verified return to stock PCM and advancing NHK World.")

if __name__=="__main__":main()
