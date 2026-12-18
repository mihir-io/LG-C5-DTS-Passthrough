"""Offline comparison of the saved audible HDMI sessions."""
from pathlib import Path
import json,re,hashlib
HERE=Path(__file__).resolve().parent

def need(ok,what):
    if not ok:raise ValueError(what)
def load(name):return json.loads((HERE/name).read_text())
def check_state(run,before,after):
    r=run["core"]
    d=r["driver"]
    need(d["active"] and d["restored"] and d["unloaded"] and d["removed"] and d["ram_clear"]
        and d["requested"] and d["flags"]==d["flags_after"]==after["flags"],"driver return")
    need(run["end"]["returned"] and run["end"]["restored"] and
         before["before"]==run["base"]["before"]==run["end"]["final"]==after["before"] and
         after["identical"] and after["absent"] and after["ram_clear"],"HDMI return")
    need(run["clean"] and run["confirmed_tail"] and r["source_done"] and run["hdmi_back"] and
         run["player_exit"]==run["tv_exit"]==0 and run["after"]==after["onn"]==
         {"app":"NHK","started":1,"mode":"3","formats":"5,6,14"},"Onn return")
    need(len(after["pcm"])==3 and all(x["row"][1:12]==["PCM","48000","HDMI_PORT3","1","PCM","2",
         "0","On","0","1","2"] for x in after["pcm"]),"PCM")
    rows=r["samples"]
    log=r["log"]
    times=[(int(t)*1000000+int(u),v) for l in log for t,u,v in re.findall(
         r"^\[\s*(\d+)\.(\d{6})\].*eARC Output Format : ([01]), 48000",l)]
    return dict(dts_samples=sum(x[1:3]==["DTS","48000"] for x in rows),samples=len(rows),
                output_unmuted=all(x[8:10]==["On","0"] for x in rows),
                accepted=sum("hd status codec=5 output-type=3" in l and "decoder=1: accepted" in l for l in log),
                format_changes=times,restored=True,guard_messages=r["errors"])

def verify():
    sync=load("vlc-sync-live.json")
    data=load("vlc-repeat-live.json")
    for name,pin in data["copies"]["files"].items():
        video=HERE/"Test videos"/name
        need(hashlib.sha256(video.read_bytes()).hexdigest()==pin,"sync transfer hash")
    for k in ("peak_s16","titles","flash_frames","onset_residual_samples","sample_rate","duration","marker_samples"):
        need(sync["media"][k]==data["dolby"][k],"different sync fixtures")
    need(sync["media"]["peak_s16"]==[0,0,2921,0,0,0] and
         max(map(abs,sync["media"]["onset_residual_samples"]))<=48,"levels or timing")
    for e in (sync,data):
        r=e["trial"]
        check=check_state(r,e["before"],e["post"])
        need(r["video"]==e["media"]["sha256"] and r["reverse_removed"] and check["accepted"]==1
             and check["dts_samples"]>20 and check["output_unmuted"],"DTS evidence")
        need([x[1] for x in check["format_changes"]]==["1","0"],"format pair")
        check["nonpcm_sec"]=(check["format_changes"][1][0]-check["format_changes"][0][0])/1e6
        print(check)
    need(sync["trial"]["core"]["errors"]==["unexpected activity","unexpected activity"]
         and len([s for _,s in sync["driver_messages"] if s=="HDMI start enabled for decoder 1"])==2,
         "retain original transition warning")
    clock=data["file_timing"]
    need(clock["measured_cues"]==400 and clock["sha256"]==data["media"]["sha256"] and
         clock["peak_using_packet_pts_ms"]<1 and len(set(clock["ms_per_pass"]))==1,"loop timing")
    need(data["trial"]["core"]["driver"]["counters"]["input_starts"]==1 and
         data["trial"]["core"]["renewals"]>20 and not data["trial"]["errors"],"repeat")
    manual=HERE/"vlc-manual-live.json"
    if manual.exists():
        e=load(manual)
        r=e["trial"]
        need(r["manual"] and not r["requests"] and not r["video"] and r["files"]==data["copies"]["files"],
             "manual playback")
        print(check_state(r,e["before"],e["post"]))
if __name__=="__main__":verify()
