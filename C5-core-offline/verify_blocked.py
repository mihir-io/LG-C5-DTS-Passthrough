"""Check the saved C5 results locally with Python's standard library only."""
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from statistics import median

ROOT=Path(__file__).resolve().parent
BUILD="516afa55cb3c61ad6c075d288439df6573ad267e"
LIMIT=20000
OPS="drop halt codec data route stop mode".split()

def check(ok,why):
    if not ok:
        raise ValueError(why)

def digest(name):
    return sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()

def verify_driver(d,s):
    check(d["target"]==s["target"] and d["target"]["build"]==BUILD and
          d["target"]["card_writes_exclusive"] and not d["target"]["hardware_mute_readback"]
          and d["adapter"]["sha256"]==s["adapter"],"target or adapter")
    rows=d["cases"]
    check(len(rows)==47 and Counter(r["outcome"] for r in rows)==d["summary"]==
          {"muted-stop":18,"stuck":4,"ordinary":1,"unresolved":24},"case totals")
    normal={(i,op) for i in (0,1) for op in OPS}
    boundary={19000:"ordinary",20000:"muted-stop",25000:"muted-stop",650000:"muted-stop",
              679999:"muted-stop",680000:"unresolved",695000:"unresolved",700000:"unresolved"}
    for r in rows:
        op,wait,case,result=r["operation"],r["blocked_us"],r["case"],r["outcome"]
        issued=r["issued"]
        names=[n for n,who in issued]
        roles=[who for n,who in issued]
        split=OPS.index(op)+1
        check(names==OPS[:len(names)] and roles==["primary"]*split+
              ["standby" if result!="ordinary" else "primary"]*(len(names)-split),case+" sequence")
        if case=="blocked":
            normal.remove((r["index"],op))
            check(wait==100000 and result=="muted-stop",op+" late return")
        elif case=="deadline":
            check(result==boundary.pop(wait),"boundary")
        elif case=="never-returns":
            check(wait is None and result=="stuck" and r["driver_code"] is None,"outstanding")
        else:
            check(result=="unresolved",case+" unexpected recovery")
        if result=="ordinary":
            check(r["driver_code"]==10 and wait<LIMIT and names==OPS,"normal")
            continue
        check(r["cutoff_us"]==LIMIT and r["driver_code"] in (None,30),"authority")
        if result=="muted-stop":
            check(names==OPS and wait<=r["elapsed_cleanup_us"]<700000
                  and r["standby_queries"]>=20 and not r["reasons"],"unverified stop")
        else:
            check("standby" not in roles,"unexpected write")
            if wait is None or wait>=680000 or case.startswith("missing-proof-"):
                check(r["standby_queries"]==0,"unconfirmed read")
    check(not normal and not boundary,"missing coverage")
    expected=set(product((0,1),("mute","connect","codec","start","route"),
                         (20000,100000,5000000,None)))
    for row in s["cases"]:
        expected.remove((row["index"],row["stage"],row["blocked_us"]))
        returned=row["blocked_us"] is not None
        event_state="never opened" if row["stage"] in ("mute","connect") else "closed"
        check(row["event_policy"]==event_state and
              row["last_step"]==row["stage"] and row["source_started"] is False and
              row["returned"]==returned and
              row["outcome"]==("setup-denied" if returned else "setup-stuck"),"setup")
    check(not expected,"setup coverage")
    print("PASS 40 setup refusals and 47 cleanup cases", d["summary"])

def verify_source(s):
    check((s["assertions"],s["simulated_bursts"],s["handoff_cases"])==(1562,750,10),"gate")
    for k in ("before_handoff_changes","after_handoff_changes"):
        rows=s[k]
        check([r["hold_ms"] for r in rows]==[100,5000,None],k)
        for r in rows:
            check(r["attempts"]==r["aborts"]==1 and 0<=r["late_us"]<r["cutoff_us"]
                  <=r["aborted_us"]<(r["hold_ms"] or 700)*1000,k+" cutoff")
    print("PASS source checks and six contended desktop lock tests")

def timing_screen(series):
    # Necessary conditions only. No positive result can authorize playback.
    # Each new reply must arrive before the preceding request's absolute
    # expiry. Adjacent measured durations alone are a lower bound.
    return (bool(series) and all(0<t<LIMIT for t in series)
            and all(a+b<LIMIT for a,b in zip(series,series[1:])))

def verify_probe(p):
    b=p["baseline"]
    check(b["mode"]=="read-only" and b["build"]==BUILD and p["temporary_probe_removed"]
          and len(b["samples"])==3 and len(p["runs"])==3,"record type")
    first=b["samples"][0]
    check(first["pcm"]==[2,1,2,0,0] and first["underflow"]==84 and
          first["controller_mute"]==first["arc_cache"]==0,"PCM mode")
    for sample in b["samples"]:
        check(all(sample[k]==first[k] for k in first if k!="duration_us"),"PCM drift")
    times=[]
    pairs=impossible=0
    check(timing_screen([4000,5000,4000]) and not timing_screen([10000,10000]) and
          not timing_screen([20000]) and not timing_screen([]),"timing screen boundary")
    for t in p["runs"]:
        check(t["reader_sha256"]==digest("clock_reader.py") and
              t["diagnostic_sha256"]=="a36854b3a57e2e75d9c1a28870733bee9ae6f022ec07fe3bf4dac0b31d1cc754"
              and t["first_status"]==16 and t["underflow"]==84 and
              LIMIT<=t["cutoff_us"]<t["late_gap_us"]==100000,"timing run")
        rows=t["rows"]
        check([r[0] for r in rows]==list(range(80)) and all(0<=cost<=dt for _,dt,cost,_ in rows)
              and [r[3] for r in rows]==[0]*16+[1]+[0]*63 and t["series_accepted"]==1,"credits")
        series=[r[1] for r in rows[16:]]
        check(not timing_screen(series) and sum(series[:2])>=LIMIT,"renewal failure")
        pairs+=len(series)-1
        impossible+=sum(x+y>=LIMIT for x,y in zip(series,series[1:]))
        times.extend(series)
    late=sum(v>=LIMIT for v in times)
    check((len(times),late,min(times),median(times),max(times),impossible,pairs)==
          (192,14,8240,12914,30782,187,189),"timing distribution")
    print("PASS read-only PCM measurements. Relay rejected.",
          late,"late of",len(times),"/",impossible,"of",pairs,"pairs too slow")

def main():
    data=json.loads((ROOT/"blocked-results.json").read_text(encoding="utf-8"))
    check(not data["live_dts"] and not data["device_writes_to_tv"],"scope")
    for files in (data["sha256_lf"],data["driver"]["sha256_lf"]):
        for name,value in files.items():
            check(digest(name)==value,"changed source "+name)
    check(data["setup"]["sha256_lf"]==digest("validate_setup.py"),"setup source")
    verify_driver(data["driver"],data["setup"])
    verify_source(data["source"])
    verify_probe(data["probe"])

if __name__=="__main__":
    main()
