"""Second, residual-coded Master Audio control. Keep the first file intact."""
from ma24_audio import source24,interleave
from sync_ma import FF,OUT,HERE,need,run,json,sha,art,TIMES,RATE,N,struct,array

NAME="C5-DTS-HD-MA-24bit-Sync.mkv"
def render():
    art()
    txt=(OUT/"sync.ass").read_text(encoding="utf8").replace("DTS core","DTS-HD MA   /   24-bit")
    txt=txt.replace("Wait for steady DTS","Check for DTS-HD MA")
    txt=txt.replace("Once locked, raise the volume gently.","Read the receiver's input format.")
    (OUT/"ma24.ass").write_text(txt,encoding="utf8")
    run(FF+["-f","lavfi","-i","color=0x0A1727:s=1280x720:r=60:d=22",
        "-itsoffset","4","-f","dts","-i","ma24.dts","-map","0:v:0","-map","1:a:0",
        "-vf","ass=ma24.ass","-c:v","libx264","-threads","4","-preset","veryfast","-crf","16",
        "-pix_fmt","yuv420p","-g","60","-c:a","copy","-metadata","title=DTS-HD MA | 24-bit sync",
        "-metadata:s:a:0","title=DTS-HD MA 24-bit | Center timing cues",NAME])

def verify():
    info=json.loads(run(["ffprobe","-v","error","-show_entries",
        "stream=codec_name,profile,sample_rate,channels,channel_layout,bits_per_raw_sample,avg_frame_rate:packet=pts_time,stream_index,size","-of","json",NAME]))
    video,audio=info["streams"]
    need(audio["profile"]=="DTS-HD MA" and audio["channel_layout"]=="5.1(side)" and
         audio["sample_rate"]=="48000" and audio["channels"]==6 and audio["bits_per_raw_sample"]=="24","HD profile")
    v,a=[sorted(float(p["pts_time"]) for p in info["packets"] if p["stream_index"]==idx) for idx in (0,1)]
    sizes=[int(p["size"]) for p in info["packets"] if p["stream_index"]==1]
    need(len(v)==1320 and max(abs(t-i/60) for i,t in enumerate(v))<.00051,"video")
    need(len(a)==1500 and max(abs(t-4-i*512/RATE) for i,t in enumerate(a))<.00051,"audio clock")
    def extract(args):
        return run(FF+["-i",NAME,"-map","0:a:0","-c:a","copy"]+args+["pipe:1"])
    track=extract(["-f","dts"])
    need(track==(OUT/"ma24.dts").read_bytes(),"muxed track")
    fallback=extract(["-bsf:a","dca_core","-f","dts"])
    need(fallback==(OUT/"ma24-core.dts").read_bytes(),"fallback")
    for rate,stride,kind in [(192000,8192,0x211),(768000,32768,0x411)]:
        wire=extract(["-dtshd_rate",str(rate),"-f","spdif"])
        need(len(wire)==stride*len(sizes),"carrier length")
        cursor=0
        for i,size in enumerate(sizes):
            pos=i*stride
            need(struct.unpack_from("<HHH",wire,pos)==(0xf872,0x4e1f,kind),"IEC burst")
            data=array.array("H",wire[pos+20:pos+20+size])
            data.byteswap()
            need(data.tobytes()==track[cursor:cursor+size],"lost extension")
            cursor+=size
        need(cursor==len(track),"end of audio")
    decoded=run(FF+["-xerror","-err_detect","crccheck+careful+explode","-i",NAME,
        "-map","0:a:0","-c:a","pcm_s32le","-f","s32le","pipe:1"])
    reference=source24()
    original=interleave(reference)
    need(original==decoded,"PCM")
    need(max(map(abs,reference))<750000,"peak")
    g=run(FF+["-i",NAME,"-map","0:v","-vf","crop=12:16:592:334,scale=1:1,format=gray","-f","rawvideo","pipe:1"])
    flashes=[i for i,y in enumerate(g) if y>224 and (not i or g[i-1]<224)]
    need([v[i] for i in flashes]==TIMES,"flash times")
    onset=[]
    for t in TIMES:
        start=round((t-4)*RATE)
        j=next(k for k in range(start-4800,start+4800) if abs(reference[k])>=74700)
        onset.append(round((a[j//512]+(j%512)/RATE-t)*1000,4))
    need(max(map(abs,onset))<1,"onsets")
    r=dict(name=NAME,audio=audio,sha256=sha((OUT/NAME).read_bytes()),source_pcm_sha256=sha(original),
        lossless_pcm_sha256=sha(decoded),core_sha256=sha(fallback),packet_count=len(a),
        checked_rates=[192000,768000],maximum_bytes=max(sizes),flash_frames=flashes,
        onset_ms=onset,peak_s24=max(map(abs,reference)))
    (OUT/"ma24.json").write_text(json.dumps(r,indent=2)+"\n")
    print(r,flush=True)
    run(FF+["-ss","7","-i",NAME,"-frames:v","1","-vf","scale=672:378","ma24.png"])
if __name__=="__main__":
    render()
    verify()
