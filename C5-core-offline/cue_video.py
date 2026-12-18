"""Generate original timed test slates. No device access. No audio transcode."""
import json,math,subprocess
from pathlib import Path
from hashlib import sha256
HERE=Path(__file__).resolve().parent
OUT=HERE/"build"/"cue"
SAMPLE=HERE.parent/"Stage2-core"
CASES={"ac3":("Dolby Digital","AC-3",SAMPLE/"control/silent.ac3","56E4C1","Dolby-Digital",500),
       "dts":("DTS core","DTS",SAMPLE/"silent.dts","75B9FF","DTS-Core",1500)}
def color(c):return "&H"+c[4:]+c[2:4]+c[0:2]+"&"
def ts(t):return "0:%02d:%02d.%02d"%(int(t)//60,int(t)%60,round(t*100)%100)
def cue(k):
    title,codec,_,accent,_,_=CASES[k]
    buf=["""[Script Info]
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
    def show(a,b,layer,cmd,s):
        buf.append("Dialogue: %d,%s,%s,Base,,0,0,0,,{%s}%s"%(layer,ts(a),ts(b),cmd,s))
    def txt(x,y,s,sz,c="ECF4FA",a=0,b=22,bold=0,align=4,space=0):
        show(a,b,3,r"\an%d\pos(%d,%d)\fs%d\1c%s\b%d\fsp%d"%(align,x,y,sz,color(c),bold,space),s)
    def poly(points,c,a=0,b=22,layer=0):
        path="m "+" l ".join("%d %d"%(round(x),round(y)) for x,y in points)
        show(a,b,layer,r"\an7\pos(0,0)\p1\1c"+color(c),path)
    def rect(x,y,w,h,c,a=0,b=22,layer=0):
        poly([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],c,a,b,layer)
    def ring(r,deg):
        angle=math.radians(deg-90)
        return 982+r*math.cos(angle),346+r*math.sin(angle)
    muted="96ABBC"
    line="253D50"
    txt(91,75,"HDMI 1    /    eARC",32,"C5D9E7",bold=1,space=1)
    txt(1189,75,"SILENT AUDIO TEST",26,muted,bold=1,align=6,space=3)
    rect(91,123,1098,2,line)
    txt(89,319,title,103,bold=1)
    txt(94,403,codec+"     /     5.1 channels     /     48 kHz",37,"B9CEDD")
    txt(94,465,"Read the input format on the receiver.",32,"8EA9C0")
    for i in range(120):
        w=1.96
        at=i*3
        inner=165 if i%5 else 155
        poly([ring(inner,at),ring(177,at),ring(177,at+w),ring(inner,at+w)],line)
        for a,b,c in ((0,4,"FFCA7E"),(4,20,accent)):
            end=round((a+(b-a)*(120-i)/120)*25)/25
            if end>a:poly([ring(inner,at),ring(177,at),ring(177,at+w),ring(inner,at+w)],c,a,end,1)
    for a,b,heading,col,desc in ((0,4,"GET READY","FFCA7E","Track starts in"),
            (4,20,"WATCH THE RECEIVER",accent,"Time remaining"),
            (20,22,"SAMPLE COMPLETE","9AB3C8","Track ended")):
        rect(94,205,9,31,col,a,b)
        txt(121,218,heading,34,col,a,b,1,4,2)
        txt(982,405,"SECONDS" if a!=20 else "DONE",24,col,a,b,1,5,3)
        txt(92,623,desc,31,"CBDBE8",a,b,1)
        txt(1189,623,"16 SECOND SAMPLE",23,"9AB3C8",a,b,1,6,2)
        for j in range(b-a):txt(982,316,"%02d"%(b-a-j) if a!=20 else "00",139,"F5FAFF",a+j,a+j+1,1,5)
        rect(92,568,1096,7,line,a,b)
        for ix in range(0,25*(b-a)):
            w=1096 if a==20 else max(2,round(1096*(ix+1)/(25*(b-a))))
            rect(92,568,w,7,col,a+ix/25,a+(ix+1)/25,1)
    (OUT/(k+".ass")).write_text("\n".join(buf)+"\n",encoding="utf8")

def run(args):
    return subprocess.check_output(args,cwd=OUT,timeout=75)
def render(k):
    title,codec,sample,_,name,packets=CASES[k]
    OUT.mkdir(parents=True,exist_ok=True)
    cue(k)
    audio=sample.read_bytes()*2
    src=k+"-16."+k
    (OUT/src).write_bytes(audio)
    target="C5-"+name+".mkv"
    ff=["ffmpeg","-v","error","-nostdin","-y"]
    run(ff+["-f","lavfi","-i","color=0x0A1622:s=1280x720:r=25:d=22","-itsoffset","4",
        "-f",k,"-i",src,"-map","0:v:0","-map","1:a:0","-vf","ass="+k+".ass",
        "-c:v","libx264","-preset","veryfast","-threads","4","-crf","17","-pix_fmt","yuv420p",
        "-g","25","-c:a","copy","-metadata","title="+title+" | HDMI 1 to eARC",
        "-metadata:s:a:0","title="+codec+" silent control",target])
    assert run(ff+["-i",target,"-map","0:a:0","-c:a","copy","-f",k,"pipe:1"])==audio
    p=json.loads(run(["ffprobe","-v","error","-select_streams","a:0","-show_entries",
        "stream=codec_name,channels,sample_rate:packet=pts_time","-of","json",target]))
    times=[float(x["pts_time"]) for x in p["packets"]]
    a=p["streams"][0]
    assert a==dict(codec_name=k,channels=6,sample_rate="48000") and len(times)==packets
    assert times[0]==4 and abs(times[-1]+16/packets-20)<.002
    run(ff+["-ss","7.2","-i",target,"-frames:v","1","-vf","scale=800:450",k+".png"])
    result=dict(name=target,sha256=sha256((OUT/target).read_bytes()).hexdigest(),packets=packets,
        first=times[0],last=times[-1],payload_sha256=sha256(audio).hexdigest(),**a)
    print(result,flush=True)
    (OUT/(k+".json")).write_text(json.dumps(result,indent=2)+"\n")
if __name__=="__main__":
    for k in CASES:render(k)
