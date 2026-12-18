"""Create and check an original 60 fps DTS core sync ruler, entirely offline."""
import json, math, subprocess, hashlib, array, shutil
from cue_video import OUT, HERE, run, color, ts
RATE=48000
FPS=60
N=16*RATE
NAME="C5-DTS-Sync.mkv"
TITLES=["High ping","Low knock","Double tick","Rising chirp","Bell chord","Falling chirp","Triple tap","Short buzz"]
TIMES=[7+1.5*i for i in range(len(TITLES))]
FF=["ffmpeg","-v","error","-nostdin","-y"]
def sha(data):return hashlib.sha256(data).hexdigest()
def need(ok,reason):
    if not ok:raise ValueError(reason)

def strikes(j):
    # offset, duration, start and end Hz, decay, harmonic weights
    if j==0:return [(0,.148,1280,1280,3.4,(1,.08))]
    if j==1:return [(0,.123,370,216,5.6,(1,.58,.17,.26))]
    if j==2:return [(i*.102,.041,1750,1430,4.4,(1,.33,.16)) for i in range(2)]
    if j==3:return [(0,.182,470,1580,1.25,(1,.18))]
    if j==4:return [(0,.228,f,f,2.9,(1,.08)) for f in (523.25,659.26,784,1050)]
    if j==5:return [(0,.182,1580,470,1.25,(1,.18))]
    if j==6:return [(i*.083,.049,775,550,4.5,(1,.42,.23)) for i in range(3)]
    return [(0,.172,274,274,.45,(1,0,.47,0,.30,0,.19,0,.13))]
def tone(j):
    wave=[0.]*int(RATE*.30)
    for at,d,a,b,decay,harm in strikes(j):
        for n in range(round(d*RATE)):
            t=n/RATE
            phi=math.tau*(a*t+.5*(b-a)*t*t/d)
            e=min(1,t/.001,(d-t)/.009)*math.exp(-decay*t/d)
            if j==7:e*=.73+.27*math.cos(math.tau*34*t)
            wave[n+round(at*RATE)]+=e*sum(w*math.sin(k*phi) for k,w in enumerate(harm,1))
    gain=(2**31-1)*10**(-21/20)/max(map(abs,wave))
    return array.array("i",(round(x*gain) for x in wave))

def decode(filepath):
    raw=run(FF+["-i",filepath,"-map","0:a:0","-c:a","pcm_s16le","-f","s16le","pipe:1"])
    pcm=array.array("h",raw)
    need(len(pcm)==N*6,"sample count")
    peak=[max(map(abs,pcm[i::6])) for i in range(6)]
    need(1900<peak[2]<3550 and max(peak[:2]+peak[3:])<10,"unexpected channel or peak "+str(peak))
    mono=pcm[2::6]
    hits=[]
    for t in TIMES:
        start=round((t-4-.25)*RATE)
        block=mono[start:start+int(.55*RATE)]
        mx=max(map(abs,block))
        need(1650<mx<3550,"cue peak")
        hits.append(start+next(i for i,x in enumerate(block) if abs(x)>=.1*mx)-round((t-4)*RATE))
        need(max(map(abs,mono[start+int(.55*RATE):start+int(1.35*RATE)]))<12,"out of cue audio")
    need(max(map(abs,mono[:int(2.95*RATE)]))<12 and max(map(abs,mono[-RATE:]))<12,"quiet lead/return")
    return peak,hits

def make_audio(codec="dts"):
    need(codec in ("dts","ac3"),"codec")
    filename="sync."+codec
    waves=[tone(j) for j in range(8)]
    def encode(advance):
        src=array.array("i",[0])*(N*6)
        for t,w in zip(TIMES,waves):
            i=round((t-4)*RATE)-advance
            src[6*i+2:6*(i+len(w))+2:6]=w
        opts=["-c:a","dca","-strict","-2","-b:a","768k"] if codec=="dts" else ["-c:a","ac3","-b:a","640k"]
        subprocess.run(FF+["-f","s32le","-ar","48000","-channel_layout","5.1(side)","-i","pipe:0"]+
          opts+["-f",codec,filename],
          input=src.tobytes(),check=True,cwd=OUT,timeout=28)
        return decode(filename)
    _,offsets=encode(0)
    advance=round(sum(offsets)/len(offsets))
    need(-10<=advance<2048,"unexpected encoder offset")
    peak,hits=encode(advance)
    need(max(map(abs,hits))<=48,"sync tolerance")
    print("Center only",peak,codec,"onset correction",advance,"samples, residuals",hits,flush=True)
    return dict(advance_samples=advance,peak_s16=peak,peak_dbfs=round(20*math.log10(peak[2]/32768),2),
                onset_residual_samples=hits,raw_offsets=offsets)
