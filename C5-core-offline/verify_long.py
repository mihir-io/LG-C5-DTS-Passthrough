"""Check only the saved 16-second trial and independently completed return."""
from pathlib import Path
import json
from verify_core_live import check,pcm,NORMAL,STOCK,DTS,stock_proof
from core_session import timed_stop

def verify(e):
    run=e["trial"]
    x=run["core"]
    d=x["driver"]
    p=run["players"]["core"]
    fresh=e["fresh"]
    check(not run["pass"] and run["error"]=="core incomplete" and x["attempted"]==[1]
          and not x["baseline_back"] and d["stop_error"]=="audio log rolled over",
          "preserve original failure")
    check(e["receiver"]["sequence"]==["PCM","No Decoder","PCM","No Decoder","PCM"]
          and e["receiver"]["dts_observed"] is False and e["nonpcm_duration"] is None,
          "receiver or unsupported duration")
    check(stock_proof(run["source"]) and run["bursts"]==1500 and p["exit"]==0 and
          "CAP true true "+DTS in p["out"] and p["out"][-1]=="RESTORED 5,6,14" and
          any(t.startswith("END 1500 768000 0 ") for t in p["out"]),"transmitter")
    check(x["source_released"] and x["trailer_ack"] and x["renewals"]>0 and
          16000000<=x["cut_us"]-x["cue_us"]<16800000,"duration or return")
    rows=x["stream"]+x["trailer"]
    check(len(rows)==760 and all(a[8]==a[9]==1 and a[6]=="On" and a[11] in (None,1)
         and a[15] in (None,1) for a in rows) and sum(a[15]==1 for a in rows)==246,"mute")
    samples=[a for a in x["stream"] if a[1]=="DTS" and a[4] and a[11]]
    check(len(samples)==215 and all(a[2]==48000 and a[3]=="UNKNOWN" and a[7]==[2,1,0,0,1]
         and a[13:15]==[5,1] for a in samples) and
          all(a[12]<b[12] for a,b in zip(samples,samples[1:])),"DSP")
    check(d["active"] and d["removed"] and d["requested"] and d["ram_clear"] and
          d["flags"]==d["flags_after"]==fresh["taint"] and d["open_us"]<23000000 and
          d["counters"]["hd_status_accepts"]==1 and d["counters"]["input_starts"]==1 and
          d["counters"]["calls_matched"]==d["counters"]["overrides"]==2 and
          d["counters"]["app_overrides"]==d["counters"]["format_changes"]==0,
          "driver counters")
    check("event5" not in d and "lines" not in d,"missing start must remain unknown")
    check(run["before"]==run["end"]["final"] and run["end"]["restored"] and
          run["end"]["returned"] and all(fresh[k]==val for k,val in run["before"].items()) and
          fresh["audio_absent"] and fresh["ram_clear"] and run["cleanup"] and
          run["onn_start"]==run["onn_end"]==NORMAL and run["hdmi_end"]==STOCK,"rollback")
    log=e["recovery_log"]
    check(log["absent"] and log["profile"]=="TrueHD" and log["bit"]==1,"post state")
    # This historical run recorded the owner's request time, not the exact
    # subprocess end. Replay against a conservative 1 s interval for tests.
    # For future runs the actual removal call supplies both endpoints.
    begin=d["window"]+d["open_us"]
    end=begin+1000000
    words="52800000 d65f03c0"
    events=log["log"]
    check(timed_stop(events,begin,end,words),"removal proof")
    for changed,a,b,w in ((events[:-1],begin,end,words),(events[-1:],begin,end,words),
                         (events,begin+1000000,end+1000000,words),
                         (events+[events[-1]],begin,end,words),(events,begin,end,"other"),
                         (events[::-1],begin,end,words),(events,begin,begin+5000000,words)):
        check(not timed_stop(changed,a,b,w),"invalid return accepted")
    base=x["base"]
    check(len(d["held_pcm"])==2 and all(pcm(a,base,1) for a in d["held_pcm"]),"held PCM")
    pre,post=e["independent"],e["return"]
    check(pre["bit"]==post["bit"]==1 and not pre["attempted"] and post["attempted"]==[0] and
          post["restored"] and len(post["after"])==len(fresh["pcm"])==3,"single restore")
    check(all(pcm(a,base,1) for a in pre["before"]+post["before"]) and
          all(pcm(a,base,0) for a in post["after"]+fresh["pcm"]) and len({(a["graph"],a["underflow"])
          for a in post["before"]+post["after"]+fresh["pcm"]})==1,"restored PCM")
    n=e["nhk"]
    check(n["moving"] and n["nhk_in_foreground"] and n["active_tracks"]==1 and
          0<n["last_frame_ns"][0]<n["last_frame_ns"][1],"NHK")
    return dict(bursts=1500,track_seconds=768000/48000,detailed=len(samples),observations=len(rows),
                dsp_counter=[samples[0][12],samples[-1][12]],
                underflow=[samples[0][10],samples[-1][10]],receiver_dts_observed=False,
                pcm_restored=True,nhk_moving=True)

if __name__=="__main__":
    data=json.loads(Path(__file__).with_name("long-core-live.json").read_text())
    print(verify(data))
    print("Rejected seven invalid removal records. No device access.")
