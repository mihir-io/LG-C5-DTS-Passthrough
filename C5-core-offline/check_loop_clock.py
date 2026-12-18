"""Offline comparison of every decoded center-channel onset with its flash."""
from cue_sync import FF,OUT,need,sha,RATE,run,json,array
from vlc_package import LOOP_PIN
from sync_loop import MOVIE

def check_loop():
    need(sha((OUT/MOVIE).read_bytes())==LOOP_PIN,"changed movie")
    pcm=run(FF+["-i",MOVIE,"-map","0:a:0","-af","pan=mono|c0=FC","-f","s16le","pipe:1"])
    need(len(pcm)==604*RATE*2,"DTS sample count")
    pts=json.loads(run(["ffprobe","-v","error","-show_entries","packet=pts_time,stream_index","-of","json",MOVIE]))
    v,a=[[float(p["pts_time"]) for p in pts["packets"] if p["stream_index"]==i] for i in (0,1)]
    grey=run(FF+["-i",MOVIE,"-map","0:v","-vf","crop=12:16:592:334,scale=1:1,format=gray","-f","rawvideo","pipe:1"])
    flashes=[i for i,y in enumerate(grey) if y>224 and (not i or grey[i-1]<224)]
    need(len(flashes)==400 and len(v)==len(grey)==36600,"flash count")
    measured=[]
    for j,i in enumerate(flashes):
        t0=round((v[i]-a[0]-.65)*RATE)
        b=array.array("h",pcm[t0*2:(t0+int(1.4*RATE))*2])
        threshold=max(map(abs,b))*.1
        need(160<threshold<360,"gain")
        idx=t0+next(k for k,x in enumerate(b) if abs(x)>=threshold)
        offset=(a[0]+idx/RATE-v[i])*1000
        packet_offset=(a[idx//512]+idx%512/RATE-v[i])*1000
        measured.append([j//8+1,1+j%8,v[i],round(offset,4),round(packet_offset,4)])
    by_pass=[round(sum(x[3] for x in measured[k:k+8])/8,4) for k in range(0,400,8)]
    data=dict(sha256=LOOP_PIN,measured_cues=len(measured),first_and_last=[measured[:8],measured[-8:]],
         ms_per_pass=by_pass,peak_absolute_ms=max(abs(x[3]) for x in measured),
         peak_using_packet_pts_ms=max(abs(x[4]) for x in measured))
    print({k:v for k,v in data.items() if k not in ("first_and_last","ms_per_pass")},by_pass[:2],by_pass[-2:])
    (OUT/"loop-clock.json").write_text(json.dumps(data,indent=2)+"\n")
    return data
if __name__=="__main__":check_loop()
