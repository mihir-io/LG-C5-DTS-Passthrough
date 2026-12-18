"""Read only the active VLC surface timing and encoded output statistics."""
from core_peer import stamp,shell,check,re,json,time
from cue_video import OUT
from vlc_dolby import focused
def sample():
    check(focused()=="vlc","no VLC")
    audio=shell("dumpsys media.audio_flinger").replace("\r","")
    t,=[part for part in audio.split("Output thread ") if "Standby: no" in part and
          "AUDIO_FORMAT_IEC61937" in part and "Sample rate: 48000 Hz" in part]
    m=re.search(r"presentation_position:\s*(\d+)\s*\|\s*sec:\s*(\d+)\s*nsec:\s*(\d+)",t)
    frames,sec,ns=map(int,m.groups())
    track=[x.split() for x in t.splitlines() if re.match(r"^\s*\d+\s+yes\s+\d+.*0D000000",x)]
    layers=shell("dumpsys SurfaceFlinger --list | grep -i '^SurfaceView.*videolan.*BLAST'").replace("\r","").splitlines()
    for layer in layers:
        if not re.fullmatch(r"SurfaceView\[org\.videolan\.vlc/[.a-zA-Z0-9]+\]\(BLAST\)#\d+",layer):continue
        values=shell("dumpsys SurfaceFlinger --latency '"+layer+"'").splitlines()
        rows=[list(map(int,line.split())) for line in values[1:] if len(line.split())==3]
        ok=[(x,y) for x,y,z in rows if 0<x<2**63-1 and 0<y<2**63-1]
        if len(ok)<80:continue
        stats=sorted((y-x)/1e6 for x,y in ok)
        return dict(utc=stamp(),frames=frames,position_time_ns=sec*10**9+ns,
            audio_underruns=int(track[0][-3]) if track else None,
            video_samples=len(stats),display_period_ns=int(values[0]),
            video_schedule_error_ms=[round(x,2) for x in (stats[0],stats[len(stats)//2],stats[-1])],
            last_vsync_ns=max(y for x,y in ok),last_target_ns=max(x for x,y in ok))
    raise ValueError("no visible video timestamps")

if __name__=="__main__":
    path=OUT/"loop-onn-clock.json"
    data=json.loads(path.read_text()) if path.exists() else []
    a=sample()
    if data:
        x=data[0]
        elapsed=(a["position_time_ns"]-x["position_time_ns"])/1e9
        print("audio sample rate",(a["frames"]-x["frames"])/elapsed, "over",elapsed,"seconds")
    data.append(a)
    print(a)
    path.write_text(json.dumps(data,indent=2)+"\n")
