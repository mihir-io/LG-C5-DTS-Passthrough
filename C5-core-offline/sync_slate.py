"""Render a timed 60 Hz ruler and check the finished Matroska file offline."""
from cue_sync import *
def art():
    buf=[r"""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
ScaledBorderAndShadow: yes
WrapStyle: 2
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Base,Segoe UI,48,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"""]
    ink="EFF6FF"; soft="B3C6DE"; mint="69E0C9"; orange="FFBC74"; dim="2E465E"
    def stamp(sec):
        # Start strictly between consecutive 60 Hz frames. Some renderers
        # truncate exact millisecond boundaries by one millisecond.
        c=max(0,int(sec*100-.1))
        return "0:00:%02d.%02d"%(c//100,c%100)
    def show(a,b,layer,cmd,s):
        buf.append("Dialogue: %d,%s,%s,Base,,0,0,0,,{%s}%s"%(layer,stamp(a),stamp(b),cmd,s))
    def txt(x,y,s,size,col=ink,a=0,b=22,align=5,bold=1,space=0):
        show(a,b,6,r"\an%d\pos(%d,%d)\fs%d\1c%s\b%d\fsp%d"%(align,x,y,size,color(col),bold,space),s)
    def poly(pts,c,a=0,b=22,layer=0):
        show(a,b,layer,r"\an7\pos(0,0)\p1\1c"+color(c),"m "+" l ".join("%d %d"%p for p in pts))
    def rect(x,y,w,h,c,a=0,b=22,layer=0):
        poly([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],c,a,b,layer)
    for i,h in enumerate([11,23,37,22,13]):
        rect(75+i*8,64-h//2,5,h,mint)
    txt(134,63,"DTS core    /    A/V sync",32,ink,align=4)
    txt(1204,65,"CENTER     /     48 kHz     /     60 fps",26,soft,align=6)
    rect(75,111,1130,2,dim)
    for a,b,cap,headline,sub,col in [
        (0,4,"GET READY","Keep volume low","Match the first sound to the white flash.",orange),
        (4,6.25,"CHECK THE RECEIVER","Wait for steady DTS","Once locked, raise the volume gently.",mint),
        (18.25,22,"TEST COMPLETE","Lower volume now","NHK World will return after HDMI resets.",orange)]:
        txt(640,205,cap,31,col,a,b,space=3)
        txt(640,310,headline,85,ink,a,b)
        txt(640,410,sub,40,soft,a,b,bold=0)
        txt(640,571,"8 distinct sounds     /     Center channel" if a==0 else
            "Listen for the high ping first" if a==4 else "The test sounds have stopped",33,col,a,b)
    for i,(t,name) in enumerate(zip(TIMES,TITLES)):
        a=t-.75;b=t+.75
        txt(640,157,"CUE  %02d   /   08"%(i+1),30,mint,a,b,space=2)
        txt(640,227,name,74,ink,a,b)
        # The onset frame changes the center target from dark to white.
        rect(577,294,126,100,"1D4552",a,b,1)
        rect(633,294,14,100,mint,a,b,2)
        rect(577,294,126,100,"FFFFFF",t,t+.06666,3)
        for k in range(-30,31):
            when=t+k/FPS
            x=640+round(k*1000/FPS)
            rect(x-6,306,12,76,ink,when,when+1/FPS,4)
            poly([(x-15,281),(x+15,281),(x,301)],ink,when,when+1/FPS,4)
        for k in range(8):
            rect(76+142*k,628,128,8,mint if k<i else ink if k==i else dim,a,b)
    a=6.25;b=18.25
    rect(140,401,1000,2,dim,a,b)
    for j in range(-10,11):
        x=640+50*j
        col=mint if j==0 else soft
        rect(x-2,402,4,23 if not j%2 else 11,col,a,b)
        if j%2==0:txt(x,454,"%+d"%(j*50) if j else "0",30,col,a,b)
    txt(140,518,"AUDIO EARLY",28,orange,a,b,align=4,space=1)
    txt(640,518,"MILLISECONDS",23,soft,a,b,space=2)
    txt(1140,518,"AUDIO LATE",28,orange,a,b,align=6,space=1)
    txt(640,578,"Read the marker at the first sound.",32,ink,a,b,bold=0)
    (OUT/"sync.ass").write_text("\n".join(buf)+"\n",encoding="utf8")

def render(codec="dts",name=NAME):
    art()
    source="sync.ass"
    if codec=="ac3":
        source="sync-ac3.ass"
        slate=(OUT/"sync.ass").read_text(encoding="utf8")
        (OUT/source).write_text(slate.replace("DTS core","Dolby Digital").replace(
            "Wait for steady DTS","Wait for Dolby Digital"),encoding="utf8")
    run(FF+["-f","lavfi","-i","color=0x0A1727:s=1280x720:r=60:d=22",
        "-itsoffset","4","-f",codec,"-i","sync."+codec,"-map","0:v:0","-map","1:a:0",
        "-vf","ass="+source,"-c:v","libx264","-threads","4","-preset","veryfast","-crf","16",
        "-pix_fmt","yuv420p","-g","60","-c:a","copy","-metadata",
        "title="+("DTS core" if codec=="dts" else "Dolby Digital")+" | A/V sync",
        "-metadata:s:a:0","title=5.1 center timing cues",name])

def verify(codec="dts",name=NAME):
    prefix="sync" if codec=="dts" else "sync-ac3"
    report=json.loads((OUT/(prefix+"-audio.json")).read_text())
    raw=(OUT/("sync."+codec)).read_bytes()
    need(run(FF+["-i",name,"-map","0:a:0","-c","copy","-f",codec,"pipe:1"])==raw,"audio changed")
    info=json.loads(run(["ffprobe","-v","error","-show_entries",
            "stream=codec_name,sample_rate,channels,channel_layout,avg_frame_rate:packet=pts_time,stream_index","-of","json",name]))
    v,a=info["streams"]
    need(a["codec_name"]==codec and a["channels"]==6 and a["sample_rate"]=="48000" and
         a["channel_layout"]=="5.1(side)" and v["avg_frame_rate"]=="60/1","format")
    video,audio=[sorted(float(p["pts_time"]) for p in info["packets"] if p["stream_index"]==i) for i in [0,1]]
    need(len(video)==22*60 and max(abs(s-i/60) for i,s in enumerate(video))<.00051,"video PTS")
    packets=1500 if codec=="dts" else 500
    need(len(audio)==packets and max(abs(s-4-i*16/packets) for i,s in enumerate(audio))<.00051,"audio PTS")
    peak,hits=decode(name)
    need(peak==report["peak_s16"] and hits==report["onset_residual_samples"] and max(map(abs,hits))<=48,"decoded onset")
    grey=run(FF+["-i",name,"-map","0:v:0","-vf","crop=12:16:592:334,scale=1:1,format=gray","-f","rawvideo","pipe:1"])
    starts=[i for i,y in enumerate(grey) if y>224 and (not i or grey[i-1]<224)]
    need(len(grey)==1320 and starts==[round(t*FPS) for t in TIMES],"flash frames "+str(starts[:25]))
    strip=run(FF+["-i",name,"-map","0:v:0","-vf","crop=1280:4:0:286,scale=1280:1,format=gray","-f","rawvideo","pipe:1"])
    errors=[]
    for i in starts:
        for k in range(-30,31):
            sample=strip[(i+k)*1280:(i+k+1)*1280]
            pts=[x for x,y in enumerate(sample) if y>185]
            need(0<len(pts)<40,"marker visibility")
            errors.append(abs((min(pts)+max(pts)+1)/2-640-k*1000/60))
    need(max(errors)<=1.5,"cursor timing "+str(max(errors)))
    report.update(marker_samples=len(errors),marker_error_ms=round(max(errors),3))
    report.update(name=name,sha256=sha((OUT/name).read_bytes()),frames=len(video),packets=len(audio),
           sample_rate=RATE,fps=FPS,stream=a,payload=sha(raw),flash_frames=starts,titles=TITLES,
           flash_seconds=[video[i] for i in starts],duration=22,first_packet=audio[0],last_packet=audio[-1])
    (OUT/(prefix+".json")).write_text(json.dumps(report,indent=2)+"\n")
    print(report,flush=True)
    for sec,n in [("6.9","early"),("7","flash"),("4.5","start")]:
        run(FF+["-ss",sec,"-i",name,"-frames:v","1","-vf","scale=832:468",prefix+"-"+n+".png"])

def create(codec):
    name=NAME if codec=="dts" else "C5-Dolby-Digital-Sync.mkv"
    prefix="sync" if codec=="dts" else "sync-ac3"
    (OUT/(prefix+"-audio.json")).write_text(json.dumps(make_audio(codec),indent=2)+"\n")
    render(codec,name)
    verify(codec,name)
if __name__=="__main__":
    import sys
    create(sys.argv[1] if len(sys.argv)>1 else "dts")
