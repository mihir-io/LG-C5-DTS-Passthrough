"""Only recorded HDMI 3 evidence. No connections."""
import json
from verify_fedora import get,check,nhk,STOCK,TRIAL,profile,BASE,LINK,CUE,read
from verify_options import normal
from verify_display import players
from verify_renew import time_of
from fast_probe import reopen,monitor,checked,fast
from dwell_probe import extended,long_monitor
from verify_join import session

def cleanup(n,build,expected_errors=()):
    r=get("fed-auto"+str(n))
    c=r["core"]
    d=c["driver"]
    baseline=get("fast-pre")
    check(r["session"]==checked(build()[0]) and r["exit"]==0 and not r["errors"] and
        r["base"]["before"]==r["end"]["final"]==baseline["profile"] and
        r["profile"]["temporary"]==profile(baseline) and r["end"]["restored"] and
        r["end"]["model_restored"] and not r["end"]["alarm"] and r["fed"]==STOCK and
        all(d.get(k) for k in ("removed","unloaded","restored","ram_clear")) and
        d["flags"]==d["flags_after"] and not d["counters"]["app_overrides"] and c["resident"]["same_instance"],"session "+str(n))
    if expected_errors:
        check(c["errors"] and all(any(text in msg for text in expected_errors) for msg in c["errors"]),"expected guard")
    else:
        check(not c["errors"],"supervisor "+str(n))
        session(n)
    return r

def return_stats(tag,delay,owner=None,hold=0,*,activation_check=None):
    r=get("fed-"+tag)
    t=r["tv"]
    codec=t["codec"]
    ident=t["instance"]
    path=t["path"]
    rate,ch=("192000","8") if codec=="DTS_HD" else ("48000","2")
    check(codec in ("DTS","DTS_HD") and not r["exit"] and not r["errors"] and ident and t["guard"]==0
          and t["menu_owner"]==0 and t["options_before"]==t["options_after"] and
          t["front"]=="com.webos.app.hdmi3" and t["options_before"]["soundOutput"]=="external_arc" and
          t["hdmi_menu"]["settings"]["uhdDeepColor"]=="4k","trial "+tag)
    if path!="earc":
        check(not t["errors"] and t["restored"][1:12]==get("fast-pre")["row"][1:12],"return "+tag)
        nhk(r["nhk"])
    else:check(not t["errors"] or t["errors"]==["home HDMI 1 / NHK did not settle"],"HDMI 1")
    check(r["code"]==checked(long_monitor(codec,path) if hold else monitor(codec,path))
        and r["source"]==checked(reopen(codec,delay,hold)),"recorded program "+tag)
    players(r,codec,[TRIAL,TRIAL])
    waits=[v[1] for k,v in r["fed"]["events"] if k=="reopen"]
    check(len(waits)==1 and waits[0]>=delay/1000,"source wait")
    ev={k:(ts,v) for ts,k,v in t["events"]}
    start,b=ev["request"][0],ev["return_reply"][0]
    check(ev["reply"][1] and ev["return_reply"][1] and ev["settled"][1]==t["options_before"] and
          ev["target"][1]["eArcSupport" if path=="earc" else "soundOutput"]==ev["request"][1],"menu")
    o=[time_of(l) for l in t["out"] if "eARC Output Format : 1," in l]
    end=t["return"]
    check(len(o)==2 and o[0]<start<b<o[1]<end,"encoded bursts "+tag)
    count=t["signal"][0][2]
    check(t["profile3"]==[TRIAL,ident,count+2] and all(p[1]==ident for p in t["signal"]) and
          all(p[2]==count+1 for p in t["signal"] if start<p[0]<b),"identity or admission")
    rows=t["rows"]
    off=next(p[0] for p in rows if p[0]>start and p[8]=="Off")
    on=next(p[0] for p in rows if p[0]>max(b,off) and p[8:10]==["On","0"])
    if activation_check is not None:
        check(path=="earc" and owner is not None,"requires timed return evidence")
        activation_check(owner,t,b,o[1],on)
    else:check(on<o[1],"physical route")
    clocks=lambda z:z[5:7]==["1","1"] and min(map(int,z[7:9]))>0 and z[9:]==[codec,rate]
    first_in=next(p[0] for p in t["signal"] if b<p[0] and clocks(p))
    windows=[]
    for i,(a,z) in enumerate(((o[0],start),(o[1],end))):
        check(any(time_of(l)==a and l.endswith("eARC Output Format : 1, "+rate) for l in t["out"])
              and any(0<=time_of(l)-a<12000 and "ARC ??? "+ch+" ch" in l and rate+" Hz" in l for l in t["out"])
              and not any("eARC Output Format : 0," in l and a<time_of(l)<z for l in t["out"]),"output "+tag)
        ss=[v for v in t["signal"] if a+1300000<v[0]<z]
        rr=[v for v in rows if a+1300000<v[0]<z]
        check(len(ss)>=3 and len(rr)>=13 and len({p[-1] for p in rr})==1 and
              all(p[1:5]==[codec,rate,"HDMI_PORT1","1"] and p[7:10]==["0","On","0"] for p in rr) and
              all(clocks(p) and p[2:5]==[count+i+1,TRIAL,"eARC"] for p in ss),"unstable output "+tag)
        windows.append((len(ss),len(rr)))
    stats=dict(name=tag,codec=codec,driver=ident,source_wait=waits[0],in_s=round((first_in-b)/1e6,3),
        earc_s=round((on-b)/1e6,3),encoded_s=round((o[1]-b)/1e6,3),windows=windows)
    if owner:
        events=[(u,k,v) for u,k,v in owner["core"]["resident"]["edid_events"] if start<u<end]
        actions=[u for u,k,v in events if k=="send"]
        joined=[(u,v) for u,k,v in events if k=="rejoined"]
        check(len(actions)==int(path!="earc") and all(u>on for u in actions) and len(joined)==1 and
              joined[0][1]==[path,ident,bool(actions),count+1],"owner "+tag)
        stats.update(early=any(k=="source already active" for u,k,v in events),updates=len(actions))
    return stats
