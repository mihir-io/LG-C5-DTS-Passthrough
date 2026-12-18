"""Verify the December 16 C5 results locally. No device access or subprocess."""
import hashlib,json
from pathlib import Path
from decimal import Decimal
from copy import deepcopy
from core_session import core_evidence
from core_profile import stock_proof

HERE=Path(__file__).resolve().parent
STOCK="29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a"
DTS="dbae8a2490cc580b8c73a89ebee8664ee812e8b108e2dfe766699f328f4c60ae"
NORMAL=dict(app="NHK",started=1,mode="3",formats="5,6,14")
def check(ok,why):
    if not ok:raise ValueError(why)

def pcm(x,base,bit):
    return (x["pcm"]==[2,1,2,0,0] and x["arc_cache"]==x["controller_mute"]==x["mixer"][5]==bit
        and x["mixer"][:5]+x["mixer"][6:]==base["mixer"][:5]+base["mixer"][6:]
        and all(x[n]==base[n] for n in ("source","decoder","controller","gain","output")))

def verify(data):
    r=data["pair"]
    a=r["source"]
    b=r["core"]
    d=b["driver"]
    p=data["fresh"]
    earlier=data["stock"]
    check(earlier["clean"] and earlier["before"]==earlier["after"]==NORMAL
          and all(x[1]=="PCM" for x in earlier["tv"]["stream"]+earlier["tv"]["trailer"])
          and "CAP true false "+STOCK in earlier["source"],"unadvertised run")
    for x in data["profile_aborts"]:
        check(x["end"]["restored"] and x["end"]["final"]==x["before"] and
              x["onn_end"]==NORMAL and x["cleanup"] and not x["players"],"profile rollback")
    check(r["pass"] and r["cleanup"] and r["exit"]==0 and r["onn_start"]==r["onn_end"]==NORMAL,
          "host return")
    check(r["before"]==r["end"]["final"] and r["end"]["restored"] and
          r["end"]["returned"] and r["end"]["db_check"]==
          {"configd_db.json":"unchanged","configd_factory_db.json":"expected bytes"} and
          r["before"]["ports"][0]==r["hdmi_end"]==STOCK and
          r["profile"]["temporary"]["ports"][0]==DTS and r["before"]["config"]=="TrueHD" and
          r["profile"]["temporary"]["config"]=="TrueHD+dts" and
          all(p[k]==val for k,val in r["before"].items()),"HDMI rollback")
    check(stock_proof(a) and all(x[12]==0 for x in a["stream"] if x[11] and x[1]=="DTS"),
          "stock control")
    for tag,t,n in (("source",a,80),("core",b,240)):
        player=r["players"][tag]
        check(player["exit"]==0 and player["out"][0]=="CAP true true "+DTS
              and player["out"][-1]=="RESTORED 5,6,14" and
              any(s.startswith("END %d %d 0 "%(n,n*512)) for s in player["out"])
              and any(s.startswith("TRAILER ") and s.endswith(" eof "+DTS) for s in player["out"]),
              "Onn "+tag)
        check(t["source_released"] and t["renewals"]>2 and t["trailer_ack"] and
              t["attempted"]==[1,0] and t["baseline_back"] and not t["errors"],"peer cutoff")
        rows=t["stream"]+t["trailer"]
        check(all(x[8]==x[9]==1 and x[11] in (None,1) and x[15] in (None,1) and
                  x[6]=="On" for x in rows) and sum(x[15]==1 for x in rows)>=30,"sampled mute")
        check(all(pcm(x,t["base"],1) for x in t["hold"]+t["stable"]) and
            all(pcm(x,t["base"],0) for x in t["after"]) and len(t["after"])==2 and
            len({(x["graph"],x["underflow"]) for x in t["stable"]+t["after"]})==1,"PCM restoration")
    check(b["active"] and d["audit"]["self_exit_reported"] and d["ready"] and d["active"] and
          d["flags"]==d["flags_after"]==p["taint"]==4097 and 0<d["open_us"]<10000000 and
          d["unloaded"] and d["restored"] and d["removed"] and d["requested"] and d["ram_clear"]
          and p["audio_absent"] and p["ram_clear"],"lifecycle")
    check(d["scope"] and d["event5"] and core_evidence(d["lines"],d["counters"])["event5"]
          and d["counters"]["app_overrides"]==d["counters"]["format_changes"]==0,"driver correlation")
    detailed=[x for x in b["stream"] if x[1]=="DTS" and x[4] and x[11]]
    check(len(detailed)>10 and all(x[2]==48000 and x[13:15]==[5,1] for x in detailed)
          and all(x[12]<y[12] for x,y in zip(detailed,detailed[1:])), "DTS data progress")
    check(all(x[7]==[2,1,0,0,1] and x[3]=="UNKNOWN" for x in detailed),"control readback changed")
    logs=p["audio_events"]
    def one(s):
        matches=[Decimal(x.split("]")[0].strip("[ ")) for x in logs if s in x]
        check(len(matches)==1,"missing or ambiguous "+s)
        return matches[0]
    accept=one(next(x for x in d["lines"] if x.endswith(": accepted")))
    on=one("eARC Output Format : 1, 48000")
    off=one("eARC Output Format : 0, 48000")
    stock=one(next(x for x in d["lines"] if x.endswith(": stock")))
    check(Decimal(d["window"])/1000000<accept<on<stock<off<one("earc_route: unloaded")
          <=Decimal(d["stopped_us"])/1000000,"event sequence")
    check(len(p["pcm"])==3 and all(pcm(x,b["base"],0) for x in p["pcm"])
        and len({(x["underflow"],x["graph"]) for x in p["pcm"]})==1,"independent PCM check")
    v=data["nhk"]
    check(v["moving"] and v["nhk_in_foreground"] and v["active_tracks"]==1 and
        0<v["last_frame_ns"][0]<v["last_frame_ns"][1],"NHK")
    check(data["receiver_lock"] is None and data["dts_hd_tested"] is False,"unsupported claim")
    for filename,digest in data["samples"].items():
        check(hashlib.sha256((HERE.parent/"Stage2-core"/filename).read_bytes()).hexdigest()==digest,
            "fixture "+filename)
    return dict(active_mute_samples=len(b["stream"])+len(b["trailer"]),
        detailed_dts=len(detailed),es_counter=[detailed[0][12],detailed[-1][12]],
        underflow_during_dts=[detailed[0][10],detailed[-1][10]],
        hal_nonpcm_us=int((off-on)*1000000),receiver_lock=None)

if __name__=="__main__":
    data=json.loads((HERE/"core-live.json").read_text(encoding="ascii"))
    result=verify(data)
    print("Verified saved C5 and Onn readings",result)
    for path,new in [
      (("pair","core","stream",3,9),0),
      (("pair","core","driver","counters","hd_status_accepts"),2),
      (("pair","core","driver","restored"),False),
      (("fresh","audio_events",1),"absent"),
      (("fresh","ports",0),DTS),
      (("receiver_lock",),True),
      (("nhk","moving"),False)]:
        altered=deepcopy(data)
        obj=altered
        for k in path[:-1]:obj=obj[k]
        obj[path[-1]]=new
        try:verify(altered)
        except ValueError:continue
        raise ValueError("accepted invalid record "+str(path))
    print("Seven altered records rejected.")
