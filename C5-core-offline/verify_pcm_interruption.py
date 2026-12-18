"""Offline checks of the captured PCM-only loss test. No device access."""
import json
from hashlib import sha256
from pathlib import Path

ROOT=Path(__file__).resolve().parent

def require(ok,why):
    if not ok: raise ValueError(why)

def verify(r):
    a,b=r["source"],r["tv"]
    require(r["removed"] and a["hdmi"] and a["edid_same"] and a["released"],"cleanup")
    require(a["fault"]=="none" and a["state"]=="RELEASED" and a["reason"]=="peer" and
            a["submitted"] and a["writes"]==a["aborts"]==1 and not a["unexpected_reply"],"shutdown")
    require(a["primed"]==a["before"]==10240 and a["stop_head"]==a["primed"]+512,
            "source frame counts")
    start,q1,r1,attempt,accepted,q2,cut,pausing,paused,flushed,released,end=a["times"]
    require(start<=q1<r1<=attempt<=accepted<q2<cut<=pausing<=paused<=flushed<=released<end,
            "clock order")
    require(start<=cut-20000<=q1 and end-q2>=70000 and released-cut<700000,"expiry")
    before,after=b["before"],b["after"]
    require(all(after[k]==v for k,v in before.items() if k!="duration_us"),"route changed")
    require(before["pcm"]==[2,1,2,0,0] and before["mixer"][5]==before["arc_cache"]==
            before["controller_mute"]==0 and before["underflow"]==10,"PCM baseline")
    first,miss=b["questions_us"]
    reads=b["read_us"]
    require(not b["errors"] and len(reads)==26 and reads[0][0]<first<miss<reads[-1][0]
            and all(0<=t<t+c<=b["elapsed_us"] for t,c in reads)
            and all(x[0]+x[1]<=y[0] for x,y in zip(reads,reads[1:])),"observation")
    require(b["elapsed_us"]-miss>70000,"insufficient open-socket interval")
    sources=["pcm_observe.py","counter_pcm.py","direct_observer.py","pcm_loss_observer.py"]
    chunks=[(ROOT/f).read_text(encoding="ascii")+"\n" for f in sources]
    chunks[2]=chunks[2].split("def observe_worker(")[0]
    require(sha256("".join(chunks).encode()).hexdigest()==r["reader"],"reader changed")
    if "source_sha256_lf" in r:
        for name,value in r["source_sha256_lf"].items():
            require(sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==value,name)
    return dict(ack_us=r1-q1,cut_from_second_us=cut-q2,pause_call_us=pausing-cut,
                paused_us=paused-cut,flushed_us=flushed-cut,released_us=released-cut,
                release_from_second_us=released-q2,release_before_receive_end_us=end-released,
                reads_after_second=sum(t>=miss for t,c in reads),android_underruns=a["underruns"])

if __name__=="__main__":
    print("PASS",verify(json.loads((ROOT/"pcm-interruption-live.json").read_text())))
