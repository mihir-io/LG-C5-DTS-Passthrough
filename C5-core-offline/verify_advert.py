"""Replay saved observations. No SSH, ADB or dependencies outside the standard library."""
from advert_sim import sha,expected,OLD,NEW,HERE,check
from verify_mat import stats
from collections import Counter
from itertools import groupby
from datetime import datetime
import sys,json,re
OUT=HERE/"build"/"advertise"
REPORT=HERE/"stable-advertising.json"
BASE=dict(app="NHK",started=1,mode="3",formats="5,6,14")
PCM=["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]

def read(tag):
    return json.loads((OUT/(tag+".json")).read_text())

def snapshot(x,b):
    check(all(x[k]==b[k] for k in ("profile","services","cache","absent","front","menu","ports")),"stock state")
    check(x["absent"] and x["front"]=="com.webos.app.hdmi1" and
          [sha(bytes.fromhex(z)) for z in x["ports"]]==b["profile"]["ports"],"driver EDID")

def control(x,b,p,target):
    ports=b["profile"]["ports"].copy()
    ports[p-1]=target
    check(x["ports"]==ports and all(x[k]==b[k] for k in ("cache","services","menu","absent","front")) and
          all(x[k]==b["profile"][k] for k in ("db","config","connected","templates")),"unexpected changes")
    check(x["edid"]["returnValue"] and all(
        x["edid"].get(k)==b["edid"][k] for k in ("deviceInfo","data")),"upstream records")

def verify_tv(t,b):
    p=t["port"]
    a,z=map(sha,expected(b,p))
    if t["mode"]=="same":z=a
    snapshot(t["before"],b)
    snapshot(t["after"],b)
    check(t["watchdog"]==0 and not t["errors"] and t["reply"]["returnValue"],"service and fallback")
    control(t["active"],b,p,z)
    check([op for _,op in t["calls"]]==[t["mode"]]+(["hdmi2","hdmi1"] if t["mode"]=="switch" else [])+["restore"],"extra requests")
    if "returned" in t:control(t["returned"],b,p,z)
    check(t["samples"] and all(s[2]==(a if s[1]=="restored" else z) for s in t["samples"]),"sample mismatch")
    return dict(port=p,operation=t["mode"],stock=a,requested=z,
        elapsed_s=round((t["calls"][-1][0]-t["calls"][0][0])/1e6,3),
        samples=dict(Counter(x[1] for x in t["samples"])),
        underflow=[int(t[k]["row"][-1]) for k in ("before","after")])

def verify_edid(b):
    control3,pilot,route=map(read,("trial-same3","trial-pilot3","trial-route1"))
    same,third,first=[verify_tv(t,b) for t in (control3,pilot,route)]
    check(all(x["digest"]==same["stock"] for x in control3["fedora"]),"unchanged update")
    f=pilot["fedora"]
    changed=[x for x in f if x.get("digest")==third["requested"]]
    check(len(changed)>=5 and f[0]["digest"]==f[-1]["digest"]==third["stock"],"Fedora EDID")
    def codes(row):return [int(re.search(r"\[(0x\w+)\]",s)[1],16) for s in row["eld"] if "coding_type" in s]
    check(all(codes(x)==[1,2,10,7,11,12] and sha(bytes.fromhex(x["edid"]))==third["requested"]
          for x in changed) and codes(f[-1])==codes(f[0])==[1,2,10,12],"Fedora audio list")
    check(all(x["digest"]==first["stock"] for x in pilot["onn"]),"unrelated input")
    third.update(eld_codes=codes(changed[-1]),fedora_reads=len(changed),unavailable=sum("error" in x for x in f),
                 onn_stock_reads=len(pilot["onn"]))
    phases=[(key,len(list(vals))) for key,vals in groupby(x["digest"] for x in route["onn"])]
    stock,target=first["stock"],first["requested"]
    check([n for n,k in phases]==[stock,sha(b""),target,sha(b""),stock] and
          phases[2][1]>60 and route["final"]==stock,"Onn transitions")
    first["onn_reads"]=[[label,k] for label,(n,k) in zip(("stock","empty","trial","empty","stock"),phases)]
    returned=[s for s in route["samples"] if s[1]=="return"]
    check(all(x[3][1:12]==PCM and x[4][1]=="1" for x in returned[-4:]),"PCM on return")
    first["nhk_moving_before_reopen"]=route["frames"][1]>route["frames"][0]
    return [same,third,first]

def verify_movie(b,name,plan):
    record=read("movie-"+name)
    tv=record["tv"]
    session=verify_tv(tv,b)
    check(record["exit"]==0 and not record["errors"] and record["app"]==BASE and
          record["final"]==session["stock"] and 0<record["moving"][0]<record["moving"][1],"movie cleanup")
    check(len(plan)==len(record["source"])==len(tv["rounds"]),"round count")
    session["rounds"]=[]
    for away,s,t in zip(plan,record["source"],tv["rounds"]):
        control(t["control"],b,1,session["requested"])
        v=stats(dict(s,tv=t),away)
        check(len(t["edid"])>=35 and all(d==session["requested"] for at,d in t["edid"]) and
              all(x["hdmi"]=="trial" for x in s["onn"]),"capabilities changed")
        left,back=[at for at,k,n in t["events"] if k=="request"]
        check(v["hdmi_audio_returned"] and v["earc_mat_s"] is not None and
              v["last"][:5]==["MAT","192000","HDMI_PORT3","1","TRUEHD"] and
              v["last"][6:10]==["0","On","0","6"] and
              any(at>back and int(n)>0 and int(cts)>0 for at,h,n,cts in t["clock_samples"]),"TrueHD failed")
        selected=Counter(x[1] for x in t["rows"] if left+3000000<x[0]<back)
        outputs=[[round((at-back)/1e6,3),m[1]] for at,line in t["outputs"]
                 if at>=back and (m:=re.search(r"ARC (mat|pcm|eac3) ",line))]
        v.update(away=away,away_audio=dict(selected),driver_edids=len(t["edid"]),events=outputs,
                 arc_checks=len(t.get("link",[])),arc_changes=[x for x in t.get("link",[]) if x[1:]!=["eARC","arc",True]])
        session["rounds"].append(v)
    return session

def finish(b):
    first,last=read("after-control"),read("end")
    for x in (first,last):
        snapshot(x,b)
        check(x["row"][1:12]==PCM and x["link"][:2]==["1","1"] and
              all(int(z)>0 for z in x["link"][2:]),"audio recovery")
    check(first["row"][-1]==last["row"][-1] and last["clock"]-first["clock"]>10000000,"PCM stability")
    nhk=json.loads((HERE/"build"/"cue"/"mat-nhk-stock-32.json").read_text())
    check(nhk["moving"] and nhk["state"]==BASE and nhk["onn"]["hdmi"]=="stock" and
          nhk["onn"]["outputs"]==[["PCM_16_BIT","48000","0x00000003"]],"NHK")
    fedora=read("fedora-final")
    check(fedora["digest"]==b["profile"]["ports"][2] and fedora["eld"]==read("fedora-pre")["eld"],"Fedora")
    return dict(first=first["utc"],last=last["utc"],pcm=last["row"],hdmi=last["link"],nhk=nhk["state"],
                frames=nhk["frames"],fedora=fedora["digest"],services=last["services"])

def stationary(b):
    r=read("control-stock")
    t=r["tv"]
    snapshot(t["before"],b)
    snapshot(t["after"],b)
    check(not r["errors"] and r["exit"]==0 and r["app"]==BASE and r["frames"][1]>r["frames"][0]>0,
          "stationary source")
    samples=[s for s in t["samples"] if s[0][0]>=t["start"]]
    check(samples[-1][0][0]-t["start"]>=70000000 and
          all(row[1:]==["eARC","arc",b["profile"]["ports"][0],b["front"]] for row in t["links"]),"stationary link")
    check(all(x["hdmi"]=="stock" for x in r["source"]),"stationary profile")
    source=r["source"]
    lock=next(i for i,x in enumerate(source) if x["outputs"] and x["outputs"][0][0]=="DOLBY_TRUEHD")
    def seconds(i):
        return round((datetime.fromisoformat(source[i]["utc"])-datetime.fromisoformat(source[lock]["utc"])).total_seconds(),3)
    changes=[[seconds(i),x["state"]] for i,x in enumerate(source) if i==lock or
             (i>lock and x["state"]!=source[i-1]["state"])]
    gaps=[[round((row[0]-t["start"])/1e6,3),int(data),int(n),int(cts)]
          for row,data,n,cts in samples if row[1]=="NO_AUDIO"]
    check(gaps and all(d==0 and n and cts for when,d,n,cts in gaps),"missing input with valid clocks")
    check(all(x["outputs"] and x["outputs"][0][0]=="DOLBY_TRUEHD" for x in source[lock:]),"stock output")
    return dict(elapsed_s=round((samples[-1][0][0]-t["start"])/1e6,3),
          samples=len(samples),arc_checks=len(t["links"]),source_samples=len(r["source"]),
          seconds_from_first_onn_truehd=changes,missing_input_time_data_n_cts=gaps,
          source_states=dict(Counter(x["state"] for x in r["source"])),
          outputs=[[round((at-t["start"])/1e6,3),k,n,rate] for at,k,n,rate in t["events"]],
          input=dict(Counter(row[1] for row,data,n,cts in samples)),
          underflow=[int(s[0][-1]) for s in (samples[0],samples[-1])])

def report():
    b=read("hdmi1")
    return dict(stock_block=OLD,temporary_block=NEW,ports=b["profile"]["ports"],services=b["services"],
        probes=verify_edid(b),sessions=[verify_movie(b,"truehd-a",[2,2]),verify_movie(b,"compare",[3,2,3])],
        stationary=stationary(b),final=finish(b))

if __name__=="__main__":
    data=report()
    if sys.argv[1:]==["--save"]:
        REPORT.write_text(json.dumps(data,indent=2)+"\n")
    check(data==json.loads(REPORT.read_text()),"summary differs from recordings")
    for session in data["sessions"]:
        for v in session["rounds"]:
            print(v["away"],v["earc_mat_s"],v["events"],v["arc_checks"],len(v["arc_changes"]),v["away_audio"])
    print("Verified per-port updates, source observations, service identities and restoration.")
