"""Check that the transition timer credit was backed by fresh hardware reads."""
from verify_reopen import *
from option_resident import OPT
def held(tag,owner=None,*,prefix="hold-"):
    stats=return_stats(prefix+tag,500,owner,180)
    r=get("fed-"+prefix+tag)
    t=r["tv"]
    events={k:(u,v) for u,k,v in t["events"]}
    a=events["reply"][0]
    b=events["return"][0]
    mode=t["path"]
    check(179000000<b-a<182000000,"three minute hold")
    inside=lambda ts:a+5200000<ts<b-900000
    sig=[s for s in t["signal"] if inside(s[0])]
    rows=[s for s in t["rows"] if inside(s[0])]
    ports=[p for u,p,d in t["port_state"] if inside(u)]
    check(len(sig)>150 and len(rows)>580 and len(ports)>150 and
          all(s[3:5]==[OPT,"None"] and s[7:9]==["0","0"] for s in sig) and
          all(s[8:10]==["Off","1"] for s in rows) and all(p[2][:3]==["0","0","1"] and
          p[3][0]=="Off" for p in ports),"off-path state")
    if mode=="optical":
        check(all(p[1][:6]==["1","1","1","0","PCM","1"] for p in ports) and
              any("OPTIC pcm" in l for l in t["out"]),"Optical PCM")
    else:check(all(p[1][:4]==["0","0","0","1"] for p in ports),"Optical unexpectedly open")
    if mode=="buds":
        samples=[(u,v) for u,k,v in t["events"] if k=="bluetooth"]
        check(events["checks"][1]>50 and samples[-1][0]-samples[0][0]>170000000 and
              all(v[0]["valid"] and v[0]["a2dp"] and v[0]["source"] and v[0]["playing"] and
                  v[1:]==["bt_soundbar",["Off","1"]] for u,v in samples),"headphone stream")
    if owner:
        w,=[w for w in owner["core"]["optical_counters"] if a-4000000<w["start"]<b]
        check(w["samples"]>3100 and w["proofs"]>180 and 165000000<w["held"]<183000000 and
              w["max_gap"]<2200000 and "rejected" not in w and
              {v[-1] for ts,v in w["changes"]}=={t["signal"][0][2]+1},"unverified guard")
        stats.update(guard=w["samples"],proofs=w["proofs"],credited_s=round(w["held"]/1e6,2))
    return dict(stats,mode=mode,held_s=round((b-a)/1e6,2))
