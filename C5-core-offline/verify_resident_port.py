"""Offline checks of the input, eARC, source and resident owner recordings."""
from pathlib import Path
import re,json,sys
from collections import Counter
from firmware import HERE,check
from advert_sim import sha,expected
LOG=HERE/"build"/"advertise"
CUE=HERE/"build"/"cue"
TARGET={"MAT":("DOLBY_TRUEHD","192000","mat",None),
        "DTS":("DTS","48000","???",5),"DTS_HD":("DTS_HD","192000","???",7)}
def read(folder,name):
    return json.loads((folder/(name+".json")).read_text())
def summarize(record,codec):
    tv=record["tv"]
    src=record["onn"]
    f,hz,label,code=TARGET[codec]
    req=[(ts,n) for ts,k,n in tv["events"] if k=="request"]
    if not req:return dict(errors=tv["errors"],last=tv["rows"][-1:])
    (leave,p),(back,one)=req
    def secs(t):return round((t-back)/1e6,3)
    def correct(x):
        return (x[1:5]==[codec,hz,"HDMI_PORT3","1"] and x[7:10]==["0","On","0"]
            and (codec!="MAT" or (x[5]=="TRUEHD" and x[10]=="6")))
    tail=[x for x in tv["rows"] if x[0]>back]
    audio=[x for x in tv["monitor"] if x[0]>back and x[2:]==["1",codec,hz]]
    events=[]
    for at,line in tv["outputs"]:
        if at<back:continue
        m=re.search(r"ARC (\S+) (\d+) ch .*?(\d+) Hz",line)
        if m:events.append([secs(at),m[1],int(m[2]),int(m[3])])
    accepts=[secs(at) for at,line in tv["outputs"] if at>=back and
          code and "hd status codec="+str(code)+" " in line and "accepted" in line]
    # Status logging may be capped in a long session. The callback label
    # alone is ambiguous. Also require LG's encoded output at that instant.
    encoded=[secs(at) for at,line in tv["outputs"] if at>=back and
             re.search(r"eARC Output Format\s*:\s*1,\s*"+hz+r"\s*$",line)]
    matches=[e[0] for e in events if e[1:]==[label,2 if codec=="DTS" else 8,int(hz)] and
        any(abs(e[0]-t)<=.01 for t in encoded)]
    evidence="MAT" if not code else "accepted status"
    if code and matches and not any(0<=matches[0]-a<=.25 for a in accepts):
        evidence=None
        # A second, independent way to validate core only. The trace must
        # show decoder 1 set to 48 (DTS), a single fresh status acceptance,
        # a new input start and new matches bracketing that exact output.
        pre=[v for v in tv["stats"] if v[0]<back]
        post=[v for v in tv["stats"] if secs(v[0])>=matches[0]]
        if (codec=="DTS" and not accepts and pre and post and
            secs(pre[-1][0])>=-1.5 and secs(post[0][0])<=1.5 and
            post[0][1]==pre[-1][1]+1 and post[0][2]>pre[-1][2] and
            post[0][3]==pre[-1][3]+1==tv["stats"][-1][3] and
            any(k=="alsa_decoder_codec" and args[-3:]==["1","48","DTS"] and
                0<=secs(t)<=matches[0] for t,k,args in tv["audio_trace"])):
            evidence="DTS decoder and fresh acceptance counter"
    last_invalid=max((i for i,x in enumerate(tail) if not correct(x)),default=-1)
    holding=tail[last_invalid+1:]
    late=[int(x[-1]) for x in tail if secs(x[0])>2.5]
    result=dict(away=p,away_s=round((back-leave)/1e6,3),accepts=accepts,outputs=events,
        first_input_s=next((secs(x[0]) for x in tail if correct(x)),None),
        first_output_s=matches[0] if matches else None,output_evidence=evidence,
        holding_since_s=secs(holding[0][0]) if holding else None,
        observed_until_s=secs(tail[-1][0]),tv_samples=len(tv["rows"]),source_samples=len(src),
        underflows_after_2_5s=late[-1]-late[0] if late else None,
        on_target=sum(any(a[0]==f or (codec=="DTS" and a==["IEC61937","48000","0x00000003"])
                          for a in v["outputs"]) for v in src),source_states=dict(Counter(v["state"] for v in src)),
        source_edid=sum(v["hdmi"]=="trial" for v in src),driver_edid=len(tv["edid"]),arc_checks=len(tv["link"]),
        accepted_at_start_end=[tv["stats"][0][-1],tv["stats"][-1][-1]],audio_data=len(audio),
        clock_at_end=tv["clock_samples"][-1][1:],last=tail[-1][1:],errors=tv["errors"]+tv["faults"]+record["errors"])
    return result
def preview(tag):
    r=read(LOG,tag)
    print("Source run",r["errors"],r["start"]["inode"] if "start" in r else None)
    for x in r["rounds"]:
        if "tv" in x:print(summarize(x,r["codec"]))

def compare_recording(r,ref,expected_profile,inode):
    codec=r["codec"]
    target=expected_profile["ports"][0]
    def device(x):
        check(x["front"]=="com.webos.app.hdmi1" and not x["absent"] and x["inode"]==inode,"resident identity")
        check(all(x[k]==ref[k] for k in ("services","cache","menu")) and
              all(x[k]==v for k,v in expected_profile.items()),"TV state")
    device(r["start"])
    check(not r["errors"] and r["exit"]==0 and len(r["rounds"])==2,"trial completed")
    if codec!="DTS":
        check(all(0<r[k][0]<r[k][1] for k in ("frames","end_frames")),"Plex video")
    results=[]
    for p,record in zip((3,2),r["rounds"]):
        tv=record["tv"]
        device(tv["control"])
        m=summarize(record,codec)
        check(tv["source"]==codec and tv["back"] and tv["final"] and tv["driver_after"] and
            not m["errors"] and m["away"]==p and abs(m["away_s"]-30)<.6,"switch")
        check([n for t,k,n in tv["events"] if k=="request"]==[p,1] and
            any(k=="foreground" and n=="com.webos.app.hdmi"+str(p) for t,k,n in tv["events"]),"foreground")
        check(len(tv["monitor"])>=35 and all(x[1]==inode for x in tv["monitor"]) and
            all(d==target for t,d in tv["edid"]) and
            all(x[1:]==["eARC","arc",True] for x in tv["link"]),"capability or eARC change")
        check(m["driver_edid"]==len(tv["monitor"])==m["arc_checks"] and
            m["source_edid"]==m["source_samples"] and m["source_samples"]>20,"coverage")
        back=next(ts for ts,k,n in tv["events"] if k=="request" and n==1)
        clocks=[x for x in tv["clock_samples"] if x[0]>back]
        check(len(clocks)>=11 and all(x[1]=="1" and int(x[2])>0 and int(x[3])>0 for x in clocks),
              "missing HDMI audio clock after return")
        check(m["first_output_s"] is not None and m["audio_data"] and m["holding_since_s"] is not None
            and m["on_target"]>0 and tv["monitor"][-1][2:]==["1",codec,TARGET[codec][1]]
            and m["observed_until_s"]>11.5 and m["observed_until_s"]-m["holding_since_s"]>=1 and
            all(int(x)>0 for x in m["clock_at_end"]),"output not confirmed")
        a,z=m["accepted_at_start_end"]
        if codec=="MAT":check(a==z and not m["accepts"] and len({tuple(x[1:]) for x in tv["stats"]})==1,
                               "unexpected DTS action")
        else:check(z>a and m["output_evidence"],"no fresh DTS status")
        results.append(m)
    h=r["nhk"]
    check(h["link"]==target and 0<h["frames"][0]<h["frames"][1] and
        h["state"]==dict(app="NHK",started=1,mode="3",formats="5,6,7,8,14") and
        h["observation"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK between trials")
    return dict(codec=codec,utc=r["utc"],rounds=results,nhk_frames=h["frames"],nhk_time=h["utc"])

def session_check(session,baseline,guarded):
    s=session
    d=s["core"]["driver"]
    check(s["tv_exit"]==0 and s.get("hdmi_back") and s["clean"] and
        all(d.get(key) for key in ("active","ready","requested","removed","unloaded","restored","ram_clear"))
        and d["flags_after"]==d["flags"] and s["core"]["resident"]["same_instance"],"driver return")
    check(s["base"]["before"]==s["end"]["final"]==baseline["profile"] and s["end"]["restored"]
        and [x[1] for x in s["end"]["requests"]]==["trial","stock"],"profile rollback")
    if "policy" in s["end"]:
        check(s["end"]["alarm"]==0 and s["end"]["model_restored"],"model restoration")
    if guarded:
        check("policy" in s["end"] and not s["errors"] and not s["core"]["errors"]
           and s["player_exit"]==0 and s["confirmed_tail"] and s["end"]["returned"] and
           s["core"]["source_done"] and s["after"]["formats"]=="5,6,14","whole-session return")
    return dict(seconds=round(d["open_us"]/1e6,2),source_exit=s["player_exit"],restored=True,
        changes=s["end"]["requests"],session_hash=s["session"],status=d.get("counters"),
        model_restored=s["end"].get("model_restored"),controller_errors=s["errors"])

def observations():
    baseline=read(LOG,"resident-pre")
    model=read(LOG,"model1")
    check(model["alarm"]==0 and not model["errors"] and model["model_restored"] and all(
        model["before"][k]==model["after"][k]==baseline[k] for k in ("profile","ports","menu","cache","services")),
        "model-only restoration")
    same=read(LOG,"policy-again")
    check(same["samples"] and all(x["config"]=="TrueHD" and x["db"]==baseline["profile"]["db"]
          for x in same["samples"]+[same["after"]]),"volatile readback")
    runs={k:read(CUE,"dts-eim-"+k) for k in ("02","03","04","06","07")}
    safety={key:session_check(s,baseline,False) for key,s in runs.items()}
    check("Onn exit 255" in runs["02"]["errors"] and not runs["03"]["errors"] and
          "unexpected activity during track transition" in runs["04"]["core"]["errors"] and
          any("Expecting value" in x for x in runs["06"]["core"]["errors"]) and
          "stale menu" in runs["07"]["core"]["errors"],"stopped comparisons")
    for n in ("05","08"):
        x=read(CUE,"dts-eim-"+n)
        d=x["core"]["driver"]
        check(not d.get("active") and d["ram_clear"] and d["removed"] and x["clean"] and
              x["end"]["alarm"]==0 and x["end"]["model_restored"] and x["end"]["restored"] and
              x["end"]["final"]==baseline["profile"],"declined startup cleanup")
        safety[n]=dict(controller_errors=x["errors"],restored=True,active=False)
    m=model["samples"][-1]
    stock=baseline["profile"]
    for key in ("connected","templates"):check(m[key]==stock[key],"OEM state")
    check(m["ports"][:3]==stock["ports"][:3] and m["ports"][3]!=stock["ports"][3] and
        m["db"]["configd_db.json"]==stock["db"]["configd_db.json"] and m["db"]["configd_factory_db.json"]==
        read(CUE,"dts-matprofile-25")["profile"]["temporary"]["db"]["configd_factory_db.json"],"model effects")
    a,z=expected(baseline,1)
    check(sha(a)==stock["ports"][0],"EDID baseline")
    gate={k:m[k] for k in stock}
    gate["ports"]=[sha(z)]+m["ports"][1:]
    pure=dict(stock,ports=[sha(z)]+stock["ports"][1:])
    check(runs["04"]["profile"]["temporary"]==gate and runs["03"]["profile"]["temporary"]==pure,
          "model comparison")
    rejected={}
    for codec in ("DTS","DTS_HD"):
        t=read(LOG,"eim-03-"+codec+"-01")["rounds"][0]["tv"]
        check(not any(k=="request" for at,k,v in t["events"]) and t["monitor"] and
            all(x[2:]==["1",codec,TARGET[codec][1]] for x in t["monitor"]) and
            all(x[1]==codec and x[4]=="0" and x[7]=="1" for x in t["rows"]) and
            all(x[1:]==[0,0,0] for x in t["stats"]),"unexplained admission stop")
        rejected[codec]=dict(samples=len(t["rows"]),observed=t["rows"][-1],counters=t["stats"][-1])
    return baseline,runs,safety,gate,pure,rejected

def verify_stock(b,names):
    result={}
    for name in names:
        x=read(LOG,name)
        check(all(x[k]==b[k] for k in ("profile","ports","services","cache","menu","front","absent"))
           and x["absent"] and x["row"][1:12]==b["row"][1:12] and x["link"][:2]==["1","1"]
           and all(int(v)>0 for v in x["link"][2:]),"stock "+name)
        result[name]=[x["clock"],int(x["row"][-1])]
    return result

def final_session(tag,schedule):
    b,r,safety,gate,pure,rejected=observations()
    owner=read(CUE,"dts-eim-"+tag)
    lifetime=session_check(owner,b,True)
    app=owner["core"]["resident"]
    check(owner["profile"]["temporary"]==gate and not app.get("fault")
          and not owner["core"].get("log_error") and app["driver_log_checks"]>100,"driver health")
    rows=app["settings"]
    check({v[2] for v in rows}=={"1","2","3"} and all(v[3] in ("passThrough","auto") for v in rows),
          "settings scope")
    health=app["health"]
    check(all(all(x<=y for x,y in zip(a[1:],z[1:])) for a,z in zip(health,health[1:])),"counter reset")
    runs=[read(LOG,"eim-"+tag+"-"+codec+"-"+serial) for codec,serial in schedule]
    instance=runs[0]["start"]["inode"]
    ret=[]
    for (codec,serial),trial in zip(schedule,runs):
        check(trial["session"]==runs[0]["session"] and trial["session"]["session"]==owner["session"]
             and trial["codec"]==codec and trial["plan"]==[3,2],"session continuity")
        q=compare_recording(trial,b,gate,instance)
        for m,t in zip(q["rounds"],trial["rounds"]):
            check(m["on_target"]==m["source_samples"],"source format")
            back=next(ts for ts,k,n in t["tv"]["events"] if k=="request" and n==1)
            check(sum(x[0]>back for x in t["tv"]["clock_samples"])==13,"clock sample count")
            if codec!="MAT":
                check(m["audio_data"]==13 and m["underflows_after_2_5s"]==0 and
                    len(m["outputs"])==1,"DTS interruption")
            else:
                gaps=[x for x in t["tv"]["monitor"] if x[0]>back and x[2]=="0"]
                intervals=[(a[0],z[0]) for a,z in zip(m["outputs"],m["outputs"][1:])
                            if a[1]=="pcm" and z[1]=="mat"]
                # The input loses packets first. LG can still report MAT
                # while the output catches up. Check both observations.
                silent=[(x[0]-back)/1e6 for x in t["tv"]["rows"] if x[0]>back and x[1]=="NO_AUDIO"]
                check(len(gaps)==len(intervals)==1 and gaps[0][3]=="NO_AUDIO" and
                      any(abs(ts-(gaps[0][0]-back)/1e6)<.01 for ts in silent) and
                      any(intervals[0][0]<=ts<=intervals[0][1] for ts in silent),"TrueHD gap")
        ret.append(q)
    check(len(ret)==3 and {v["codec"] for v in ret}==set(TARGET),"codec coverage")
    all_rounds=[t for x in ret for t in x["rounds"]]
    return dict(session=tag,instance=instance,guard=lifetime,rounds=ret,
        tv_edid_and_earc=sum(t["arc_checks"] for t in all_rounds),source_edid=sum(t["source_edid"] for t in all_rounds),
        sound_reads=len(rows),sound_retries=sum(int(v[4]) for v in rows),
        driver_checks=app["driver_log_checks"],profile=gate,stock=b["profile"],
        earlier_runs=safety,edid_only=rejected)

def evidence():
    result=final_session("09",[("DTS_HD","01"),("MAT","01"),("DTS","03")])
    ref=read(LOG,"resident-pre")
    for suffix in ("01","02"):
        attempt=read(LOG,"eim-09-DTS-"+suffix)
        check(not attempt["rounds"] and attempt["errors"][0].startswith("player did not lock")
            and attempt["nhk"]["frames"][0]<attempt["nhk"]["frames"][1],"VLC preflight")
    result["vlc_preflight_stops"]=2
    prior=read(LOG,"eim-04-DTS-01")
    result["earlier_core"]=compare_recording(prior,ref,result["profile"],prior["start"]["inode"])
    check(all(m["accepts"] for m in result["earlier_core"]["rounds"]),"earlier explicit core status")
    restore=verify_stock(ref,["restored0"+n for n in "456789"]+["resident-final"])
    h=read(LOG,"health-after09")
    onn=read(CUE,"mat-nhk-stock-33")
    fed=read(LOG,"fedora-resident-end")
    check(h["services"]==ref["services"] and h["audiod.service"]==read(LOG,"health-ready09")["audiod.service"]
        and "NRestarts=0" in h["audiod.service"] and h["ram_clear"] and h["removed"] and not h["faults"],"service state")
    check(restore["resident-final"][0]>restore["restored09"][0]+10000000 and
          restore["resident-final"][1]==restore["restored09"][1],"PCM underflow")
    check(fed["digest"]==ref["profile"]["ports"][2] and fed["edid"]==ref["ports"][2],"Fedora HDMI 3")
    check(onn["state"]==dict(app="NHK",started=1,mode="3",formats="5,6,14") and onn["moving"]
        and onn["onn"]["hdmi"]=="stock" and onn["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]]
        and read(LOG,"local-eim-03")["removed"],"Onn cleanup")
    result["restore"]=dict(verified=restore,services=h["services"],audiod=h["audiod.service"],
        fedora_hdmi3=fed["digest"],nhk=onn["state"],frames=onn["frames"],cleared=True)
    return result

if __name__=="__main__":
    if sys.argv[1:] in ([],["--save"]):
        result=evidence()
        path=HERE/"resident-port-results.json"
        if "--save" in sys.argv:
            with path.open("x") as f:json.dump(result,f,indent=2)
        check(json.loads(path.read_text())==result,"saved result drift")
        print("Complete",result["source_edid"],"source samples,",result["tv_edid_and_earc"],"eARC + EDID checks")
        for x in result["rounds"]:
            for v in x["rounds"]:
                print(x["codec"],v["away"],v["first_output_s"],v["output_evidence"],v["underflows_after_2_5s"])
    else:
        for name in sys.argv[1:]:preview(name)
