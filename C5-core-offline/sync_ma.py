"""Verify genuine DTS-HD MA, its playable core, clock, levels and HDMI packing."""
from ma_audio import original, build, need, array, OUT, FF, run, json, sha, N, RATE
from sync_slate import art, HERE
from cue_sync import TIMES,TITLES
import struct
FILE="C5-DTS-HD-MA-Sync.mkv"

def render():
    art()
    ass=(OUT/"sync.ass").read_text(encoding="utf8")
    ass=ass.replace("DTS core","DTS-HD MA").replace("Wait for steady DTS","Check for DTS-HD MA")
    ass=ass.replace("Once locked, raise the volume gently.","Read the receiver's input format.")
    (OUT/"ma.ass").write_text(ass,encoding="utf8")
    run(FF+["-f","lavfi","-i","color=0x0A1727:s=1280x720:r=60:d=22",
        "-itsoffset","4","-f","dts","-i","ma.dts","-map","0:v:0","-map","1:a:0",
        "-vf","ass=ma.ass","-c:v","libx264","-threads","4","-preset","veryfast","-crf","16",
        "-pix_fmt","yuv420p","-g","60","-c:a","copy","-metadata","title=DTS-HD MA | A/V sync",
        "-metadata:s:a:0","title=DTS-HD Master Audio 5.1 | Center timing cues",FILE])

def verify():
    info=json.loads(run(["ffprobe","-v","error","-show_entries",
            "stream=codec_name,profile,sample_rate,channels,channel_layout,bits_per_raw_sample,avg_frame_rate:packet=pts_time,stream_index,size","-of","json",FILE]))
    video,audio=info["streams"]
    need(audio["codec_name"]=="dts" and audio["profile"]=="DTS-HD MA" and
         audio["sample_rate"]=="48000" and audio["channel_layout"]=="5.1(side)" and
         audio["channels"]==6 and audio["bits_per_raw_sample"]=="16" and
         video["avg_frame_rate"]=="60/1","wrong media profile")
    vs,ads=[sorted(float(p["pts_time"]) for p in info["packets"] if p["stream_index"]==idx) for idx in (0,1)]
    need(len(vs)==1320 and max(abs(t-i/60) for i,t in enumerate(vs))<.00051,"video cadence")
    need(len(ads)==1500 and max(abs(t-4-i*512/RATE) for i,t in enumerate(ads))<.00051,"DTS clock")
    need(all(int(p["size"])==2120 for p in info["packets"] if p["stream_index"]==1),"access units")
    def audio_stream(args):
        return run(FF+["-i",FILE,"-map","0:a:0","-c:a","copy"]+args+["pipe:1"])
    raw=audio_stream(["-f","dts"])
    need(raw==(OUT/"ma.dts").read_bytes(),"remux")
    fallback=audio_stream(["-bsf:a","dca_core","-f","dts"])
    need(fallback==(OUT/"sync.dts").read_bytes(),"core fallback")
    # Compare every output sample, including channels that must stay silent.
    ref=original()
    src=array.array("h",[0])*(6*N)
    src[2::6]=ref
    decoded=run(FF+["-xerror","-err_detect","crccheck+careful+explode","-i",FILE,
        "-map","0:a:0","-c:a","pcm_s16le","-f","s16le","pipe:1"])
    need(decoded==src.tobytes(),"failed 16-bit sample comparison")
    core_pcm=run(FF+["-f","dts","-i","sync.dts","-c:a","pcm_s16le","-f","s16le","pipe:1"])
    need(len(core_pcm)==len(decoded) and core_pcm!=decoded,"extension not distinguished")
    need(2650<max(map(abs,ref))<3000,"peak")
    # Each type IV burst must include the entire extension after word reordering.
    wire=audio_stream(["-dtshd_rate","768000","-f","spdif"])
    need(len(wire)==32768*1500,"HBR length")
    for i in range(1500):
        offset=i*32768
        need(struct.unpack_from("<4H",wire,offset)==(0xf872,0x4e1f,0x411,2136),"HBR header")
        w=array.array("H",wire[offset+8:offset+20+2120])
        w.byteswap()
        payload=w.tobytes()
        need(payload[:12]==bytes.fromhex("0100000000000000fefe0848") and
             payload[12:]==raw[i*2120:(i+1)*2120],"HBR payload differs")
    frames=run(FF+["-i",FILE,"-map","0:v","-vf","crop=12:16:592:334,scale=1:1,format=gray","-f","rawvideo","pipe:1"])
    flashes=[i for i,y in enumerate(frames) if y>224 and (not i or frames[i-1]<224)]
    need([vs[i] for i in flashes]==TIMES,"flash timing")
    offsets=[]
    for t in TIMES:
        start=round((t-4)*RATE)
        pos=next(i for i in range(start-4800,start+4800) if abs(ref[i])>=292)
        offsets.append(round(1000*(ads[pos//512]+(pos%512)/RATE-t),5))
    need(max(map(abs,offsets))<1,"sync")
    marker=run(FF+["-i",FILE,"-map","0:v","-vf","crop=1280:4:0:286,scale=1280:1,format=gray","-f","rawvideo","pipe:1"])
    m=[]
    for i in flashes:
        for k in range(-30,31):
            pts=[x for x,y in enumerate(marker[(i+k)*1280:(i+k+1)*1280]) if y>185]
            m.append(abs((min(pts)+max(pts)+1)/2-640-k*1000/60))
    need(max(m)<1.5 and len(m)==488,"sync ruler")
    report=dict(name=FILE,sha256=sha((OUT/FILE).read_bytes()),audio=audio,packet_count=len(ads),
        raw_sha256=sha(raw),fallback_sha256=sha(fallback),lossless_pcm_sha256=sha(decoded),
        source_pcm_sha256=sha(src.tobytes()),core_pcm_sha256=sha(core_pcm),samples_per_channel=N,
        hbr_bursts=1500,verified_hd_payload_bytes=len(raw),peak_s16=max(map(abs,ref)),
        titles=TITLES,flash_frames=flashes,first_onset_ms=offsets,marker_positions=len(m),
        marker_max_error_ms=round(max(m),3))
    (OUT/"ma.json").write_text(json.dumps(report,indent=2)+"\n")
    run(FF+["-ss","4.6","-i",FILE,"-frames:v","1","-vf","scale=768:432","ma-lead.png"])
    print(report)
if __name__=="__main__":
    build()
    render()
    verify()
