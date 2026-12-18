"""Check the local C5 and Onn observations without any device connections."""
from pathlib import Path
from statistics import median
import hashlib
import json

ROOT=Path(__file__).resolve().parent
def check(ok,msg):
    if not ok:raise ValueError(msg)

def state(s):
    return {k:v for k,v in s.items() if k!="duration_us"}

def isolated(r,done):
    rows=r["rows"]
    check(len(rows)==r["count"]==750,"incomplete isolated window")
    limit=20000
    for i,row in enumerate(rows):
        start,due=row[:2]
        # TV absolute origin is the first scheduled reading. The source
        # starts its own 8 s clock before reading the first timestamp.
        check(i*32000//3<=start<row[done]<due,"isolated late check")
        if i:
            cap=8000000+(rows[0][0] if done==3 else 0)
            check(due==min(limit,cap),"isolated extension")
        limit=start+20000
        if done==3:check(0<row[2]<=row[3]-start,"read duration")
    values=[row[done]-row[0] for row in rows]
    print("PASS 750 local intervals, median / max / least margin in us",
          median(values),max(values),min(r[1]-r[done] for r in rows))

def verify_peer(name,r):
    tv,src=r["tv"],r["source"]
    check(tv["worker_reaped"] and state(tv["before"])==state(tv["after"]) and
          tv["after"]["underflow"]==84 and tv["after"]["controller_mute"]==0,name+" PCM change")
    series=src["rows"]
    total=0
    last_request=-1
    previous_use=-1
    pipelined=len(series[0])==5
    last_answer=0
    pending=[]
    reply_deadline=20000
    for i,row in enumerate(series):
        at,old,answer,use=row[:4]
        check(last_request<at<old<=8000000,name+" request")
        if pipelined:
            check(i==0 or at-last_request>=5500,name+" spacing")
            pending=[t for t in pending if not t or t>at]
            check(len(pending)<2,name+" too many requests")
            pending.append(answer)
        if use!=0:
            check(at<=answer<reply_deadline and answer>last_answer,name+" stale reply")
            check(reply_deadline==(row[4] if pipelined else old),name+" renewed before reply")
            last_answer=answer
            reply_deadline=min(at+20000,8000000)
        if use>0:
            check(answer<=use<reply_deadline and use>previous_use,name+" elapsed use")
            if not name.startswith(("short-","slow-")):
                check(total*32000//3<=use<(total+1)*32000//3,name+" slot")
            if i+1<len(series) and series[i+1][2]:
                check(use<=series[i+1][2],name+" superseded")
            previous_use=use
            total+=1
        last_request=at
    check(total==src["accepted"] and total<=r["count"] and src["cut_us"]>=previous_use,name+" source")
    if src["state"]=="reply_expired":check(src["cut_us"]>=src["due_us"],name+" premature timeout")
    ok=tv["state"]==src["state"]=="complete"
    check(ok==(total==r["count"]),name+" disagreement")
    check(tv["observations"]>=total,name+" more counts than TV replies")
    if name.startswith("split-"):
        check(all(0<=age<20000 for _,age,_ in tv["rows"]),name+" stale local status")
        check(tv["observations"]==len(tv["rows"]),name+" response count")
    elif tv["state"]=="observer_expired":
        check(tv["rows"][-1][1]==-1,name+" expiry without lost status")
    if r["delay_after_read"]:
        check(not ok and tv["state"]!="complete",name+" delay accepted")
    return ok

def main():
    d=json.loads((ROOT/"direct-results.json").read_text(encoding="ascii"))
    for f,sha in d["sha256_lf"].items():
        check(hashlib.sha256((ROOT/f).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==sha,f)
    a,b=d["isolated_c5"],d["isolated_onn"]
    check(a["worker_reaped"] and a["state"]=="complete" and state(a["before"])==state(a["after"]),
          "end state")
    check(b["late_accepted"] is False and b["cutoff_us"]>=20000,"source cutoff")
    isolated(a,3)
    isolated(b,2)
    trials=d["timings"]
    check(len(trials)==18 and len(set(d["counters_removed"]))==6,"missing records")
    passed=set()
    for label,r in trials.items():
        check(label==r["trial"] and r["counter_sha256"] in d["counters_removed"],label+" artifact")
        if verify_peer(label,r):passed.add(label)
    full=[r for r in trials.values() if r["count"]==750]
    check(passed=={"pulse-a","split-confirm"} and len(full)==8 and
          max(r["source"]["accepted"] for r in full)==344,"unexpected conclusion")
    print("PASS 18 captured exchanges, two complete short runs, 0 of 8 complete full runs")
    print("Live audio remains disabled")

if __name__=="__main__":main()
