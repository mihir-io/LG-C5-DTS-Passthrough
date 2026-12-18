"""Check measurements of the completed one-shot PCM diagnostic offline."""
from hashlib import sha256
import json
from pathlib import Path
from pcm_observe import BUILD,PCM,observed,require
from pcm_window import compare
from verify_card import saved

HERE=Path(__file__).resolve().parent

def verify(record):
    saved()
    prepared=json.loads((HERE/"card-live.json").read_text())
    require(record["module_sha256"]==prepared["target"]["digest"] and
            record["revision"]==prepared["target"]["revision"] and
            record["mode"]==0,"wrong package")
    for name,digest in record["sources"].items():
        require(sha256((HERE/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()==digest,name)
    r=record["supervisor"]
    v=record["readback"]
    require(r["build"]==v["build"]==BUILD and r["audit_requested"] is True and
            r["audit_attempted"] is True and r["ready_for_dts"] is False and
            r["baseline_back"] and r["removed"] and not r["errors"],"supervisor")
    a=r["audit"]
    require(a["self_exit_reported"] and a["connected"] and a["lines"]==v["records"]==45
            and v["complete"] and v["ram_clear"] and v["no_extension"] and v["stock_gate"],
            "diagnostic or cleanup incomplete")
    require(a["adec1"]==v["decoder1"]==[1,1,1] and v["decoder0"]==[0,0,0]
            and v["status_bound"]==[4] and v["label_count"]==[6],"decoder status")
    require(v["clock"][:5]==[1,1,1,0,48000] and a["clock_hz"]==48000 and
            a["initial"]==v["format"][:3]==[0,48000,2] and
            v["output"][:4]==[3,0,2,48000] and v["output"][-2:]==[1,1]
            and a["output3"]==[3,0,2,48000,1] and v["mute_shadow"]==0,"PCM output")
    base=r["baseline"]
    require(len(r["after"])==3 and r["fresh_utc"]>r["read_utc"] and
            v["read_utc"]>r["fresh_utc"] and r["taint_before"]==r["taint_after"]
            and base["pcm"]==PCM and base["underflow"]==19 and observed(base)==(0,0,0),
            "baseline or independent postcheck")
    for row in [*r["after"],r["fresh"]]:
        compare(base,row,0)
    samples=[]
    for side in ("native_before","native_after"):
        state=r[side]
        require({k:v for k,v in state.items() if k!="usec"}==
                {k:v for k,v in prepared["capture"]["native"].items() if k!="usec"}
                and len(state["usec"])==12 and state["81"]==base["mixer"],"native state")
        samples.extend(state["usec"])
    require(min(samples)>0 and max(samples)<20000,"native read cost")
    nhk=record["nhk_after"]
    t0,t1=nhk["last_frame_ns"]
    require(nhk["nhk_in_foreground"] and nhk["active_tracks"]==1 and nhk["moving"]
            and nhk["when_utc"]>r["read_utc"] and 0<t0<t1 and record["adb_disconnected"],
            "NHK playback")
    return len(samples),min(samples),max(samples)

if __name__=="__main__":
    data=json.loads((HERE/"card-audit-live.json").read_text())
    n,lo,hi=verify(data)
    print(f"PASS. PCM kernel diagnostic, {n} native readings ({lo} to {hi} us), "
          "three PCM rechecks and independent SSH confirmation. "
          "No module or test files left. NHK advancing. No DTS playback.")
