"""Use one uninterrupted DTS track for all passes. No VLC setting changes."""
from cue_sync import *
from sync_slate import art
from vlc_package import sync_assets
REPEATS=50
MOVIE="C5-DTS-Loop.mkv"
def build():
    sync_assets()
    art()
    audio=(OUT/"sync.dts").read_bytes()
    need(sha(audio)==json.loads((OUT/"sync.json").read_text())["payload"] and len(audio)==1500*1024,"DTS source")
    # Repeat complete 512-sample packets in quiet gaps. No re-encoding.
    head=211*1024
    end=head+1125*1024
    track=audio[:head]+audio[head:end]*REPEATS+audio[end:]
    (OUT/"loop.dts").write_bytes(track)
    run(FF+["-f","lavfi","-i","color=0x0A1727:s=1280x720:r=60:d=22",
        "-vf","ass=sync.ass","-c:v","libx264","-threads","4","-preset","veryfast","-crf","17",
        "-pix_fmt","yuv420p","-x264-params","repeat-headers=1:bframes=0:keyint=60:min-keyint=1",
        "-force_key_frames","6.25,18.25","-f","h264","cycle.264"])
    rec=json.loads(run(["ffprobe","-v","error","-show_entries","packet=pos,flags","-of","json","cycle.264"]))["packets"]
    need(len(rec)==1320 and all("K" in rec[k]["flags"] for k in (0,375,1095)),"video boundaries")
    a,b=[int(rec[k]["pos"]) for k in (375,1095)]
    raw=(OUT/"cycle.264").read_bytes()
    (OUT/"loop.264").write_bytes(raw[:a]+raw[a:b]*REPEATS+raw[b:])
    run(FF+["-fflags","+genpts","-r","60","-f","h264","-i","loop.264","-itsoffset","4",
        "-f","dts","-i","loop.dts","-map","0:v","-map","1:a","-c","copy",
        "-metadata","title=DTS core | Repeating sync cues",MOVIE])
    need(run(FF+["-i",MOVIE,"-map","0:a:0","-c","copy","-f","dts","pipe:1"])==track,"DTS packets")
    info=json.loads(run(["ffprobe","-v","error","-show_entries","packet=pts_time,stream_index","-of","json",MOVIE]))
    v,a=[[float(p["pts_time"]) for p in info["packets"] if p["stream_index"]==i] for i in (0,1)]
    need(len(v)==1320+(REPEATS-1)*720 and max(abs(t-i/60) for i,t in enumerate(v))<.00051,"video timeline")
    need(len(a)==1500+(REPEATS-1)*1125 and max(abs(t-4-i*512/48000) for i,t in enumerate(a))<.00051,"DTS timeline")
    grey=run(FF+["-i",MOVIE,"-map","0:v","-vf","crop=12:16:592:334,scale=1:1,format=gray","-f","rawvideo","pipe:1"])
    flashes=[i for i,y in enumerate(grey) if y>224 and (not i or grey[i-1]<224)]
    need(len(grey)==len(v) and flashes==list(range(420,420+REPEATS*720,90)),"flash timing or broken loop")
    result=dict(sha256=sha((OUT/MOVIE).read_bytes()),duration=len(v)/60,loops=REPEATS,flashes=len(flashes),
             frames=len(v),packets=len(a),first=flashes[0]/60,last=flashes[-1]/60,source=sha(audio))
    (OUT/"loop.json").write_text(json.dumps(result,indent=2)+"\n")
    print(result)
if __name__=="__main__":build()
