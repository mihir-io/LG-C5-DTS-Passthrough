"""Recheck the December 17 physical cable traces locally. No device commands."""
import json
from verify_fedora import check,nhk,source,get,profile,verify_stock,STOCK,TRIAL
from verify_renew import time_of
from renew_source import OPT

def stable(xs,codec):
    rate="192000" if codec=="DTS_HD" else "48000"
    for row,links,h,out,ident,count in xs:
        check(h[:2]==["1","1"] and min(map(int,h[2:4]))>0 and h[4:]==[codec,rate]
          and row[1:5]==[codec,rate,"HDMI_PORT1","1"] and row[7:10]==["0","On","0"]
          and out[2][:4]==["1","1","0","Pass-Through"] and out[3][0]=="On"
          and links[1][0]==links[2][0]=="1", "unconfirmed input/output "+codec)
    check(len(xs)>7 and len({(x[0][-1],x[4],x[5]) for x in xs})==1,"counter change")
    return len(xs)

def edge(x,i):
    return [a[0][0] for j,a in enumerate(x["rows"]) if j and a[1][i][0]!=x["rows"][j-1][1][i][0]]

def windows(x,formats,*,source_lost_at_unplug=False):
    r=x["rows"]
    check(not x["exit"] and all(z[4]==x["ready"][1] for z in r),"driver identity")
    accepts=[l for l in x["out"] if "accepted" in l]
    encoded=[l for l in x["out"] if "eARC Output Format : 1," in l]
    check(len(formats)==len(encoded)==len(accepts)==len(x["fed"]),"one output per clip")
    evidence=[]
    for i,codec in enumerate(formats):
        source(x["fed"][i],codec,source_lost_at_unplug and i==0)
        rate,ch,key=("192000","8","7") if codec=="DTS_HD" else ("48000","2","5")
        ts=time_of(encoded[i])
        check("hd status codec="+key+" " in accepts[i] and encoded[i].endswith("1, "+rate)
            and any(0<=time_of(l)-ts<10000 and "ARC ??? "+ch+" ch" in l and rate+" Hz" in l for l in x["out"]),
            "encoded callback")
        end=min([v for _,v,k in x["operations"] if v and v>ts and k in ("core","ma","end","source cutoff")]
                +[r[-1][0][0]])
        late=[z for z in r if ts+1800000<z[0][0]<end-350000]
        check(not any(ts<time_of(l)<end-350000 and "eARC Output Format : 0," in l for l in x["out"]),
              "PCM fallback inside clip")
        evidence.append([codec,stable(late,codec),round((end-ts)/1e6,2)])
    return evidence

def verify():
    b=get("cable-pre")
    verify_stock(b,["cable-post3","cable-final"])
    end=get("cable-final")
    for x in (b,end):x["edid"]["data"].sort(key=lambda z:z["inputPort"])
    check(b["edid"]==end["edid"],"EDID service state")
    f=get("fedora-cable-final")
    check(f["digest"]==STOCK and f["edid"]==b["ports"][2],"Fedora stock")
    a=get("health-cable-end")
    z=get("health-cable-stable")
    for h in (a,z):
        check(h["removed"] and h["ram_clear"] and not h["faults"] and h["services"]==b["services"] and
              h["audiod.service"]==get("health-plex-end")["audiod.service"] and
              "NRestarts=0" in h["audiod.service"] and h["row"][1:12]==b["row"][1:12],"final state")
    check(a["row"][-1]==z["row"][-1] and z["clock"]-a["clock"]>=20000000,"PCM settling")
    out={"pcm_interval_s":round((z["clock"]-a["clock"])/1e6,2),"sessions":[]}
    for n in [10,11,12]:
        r=get("fed-auto"+str(n))
        c=r["core"]
        d=c["driver"]
        s=c["resident"]
        check(s["same_instance"] and not s.get("fault") and s["driver_log_checks"] and not c.get("log_error")
              and d["flags"]==d["flags_after"] and all(d[k] for k in ("removed","restored","ram_clear","unloaded"))
              and r["end"]["model_restored"] and not r["end"]["alarm"] and r["base"]["before"]==b["profile"]
              and r["profile"]["temporary"]==profile(b),"rollback")
        if n==12:
            check(r["end"]["restored"] and r["end"]["final"]==b["profile"] and r["fed"]==STOCK
                  and not c["errors"] and not r["errors"],"final cleanup")
            nhk(r["nhk"])
        out["sessions"].append([n,s["driver_log_checks"],c["errors"][:1],r["end"]["restored"]])
    hd,core="DTS_HD","DTS"
    tests={"idle1":[hd,core,hd],"live1":[hd],"rejoin3":[hd,core],"bridge1":[hd],"rejoin2":[hd,core,hd]}
    runs={name:get("cable-"+name) for name in tests}
    for name,x in runs.items():
        if name not in ("live1","bridge1"):
            nhk(x["nhk"])
            check(not x["errors"] and x["home"][:2]==[0,b["front"]],"NHK return")
        out[name]=windows(x,tests[name])
    idle=runs["idle1"]
    off,on=edge(idle,0)
    check(not edge(idle,1) and not edge(idle,2) and all(s[5][2]==TRIAL for s in idle["signal"]),"other connection")
    out["edge_samples"]=[stable([z for z in idle["rows"] if abs(z[0][0]-t)<4200000],k)
                         for t,k in ((off,hd),(on,core))]
    active=runs["live1"]
    unplug,=edge(active,2)
    check(active["home"][1]=="com.webos.app.home" and
          active["rows"][-1][2][0:4]==["0"]*4 and
          get("fed-auto10")["core"]["errors"][0]=="unexpected input or menu"
          and get("fedora-cable-join3")["digest"]==STOCK,"HDMI 3 loss")
    check(idle["ready"][1]==active["ready"][1]!=runs["rejoin3"]["ready"][1],"HDMI 3 session")
    bridge=runs["bridge1"]
    off,on=edge(bridge,1)
    off_rows=[z for z in bridge["rows"] if z[0][0]>=off]
    check(bridge["ready"][1]==runs["rejoin3"]["ready"][1]!=runs["rejoin2"]["ready"][1]
          and all(z[5]==3 for z in off_rows) and get("fedora-cable-sinkout")["digest"]==OPT,"sink loss")
    check(all(z[2]=="None" and z[4]["soundOutput"]=="tv_speaker"
              for z in bridge["signal"] if z[0]>on),"speaker fallback")
    w,=get("fed-auto11")["core"]["optical_counters"]
    check(len(w["changes"])==1 and 16000000<=w["last"]-w["rejoined"]<17000000,"receiver deadline")
    out["orei"]={"disconnected_s":round((on-off)/1e6,2),"unchanged_counter_samples":w["samples"],
                 "guard_after_power_s":round((w["last"]-w["rejoined"])/1e6,3)}
    restored=get("cable-restore-r1")
    select=get("cable-selection-first")
    check(restored["original"]["soundOutput"]=="tv_speaker" and restored["menu"]==b["menu"]
          and restored["activation"]=="eARC" and select["before"]==get("cable-post2")["profile"]["ports"][2]
          and select["before"]!=STOCK and select["selected"]==STOCK and not select["guard"] and
          select["final"]["profile"]==b["profile"],"stock input refresh")
    return out

if __name__=="__main__":print(json.dumps(verify()))
