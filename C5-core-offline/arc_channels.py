"""Build a short, low-level, isolated DTS core 5.1 identification sequence."""
import array
import math
import subprocess

from arc_edid import digest
from firmware import check
from functools import lru_cache

RATE=48000
# FFmpeg 5.1(side) order is FL FR FC LFE SL SR. Walk clockwise around the room.
ORDER=(0,2,1,5,4,3)
TITLES=("Front left","Center","Front right","Surround right","Surround left","Subwoofer")
FREQUENCIES=(530,710,910,2625,790,58)
MARKS=tuple((3+2*i)*RATE for i in range(6))


def encode():
    audio=array.array("i",[0])*(16*RATE*6)
    for n,(index,at,hz) in enumerate(zip(ORDER,MARKS,FREQUENCIES)):
        bass=index==3
        level=-35 if bass else (-27 if index==5 else -24)
        peak=round((2**31-1)*10**(level/20))
        duration=.38 if bass else .17
        count=2 if n>=3 else 1
        for num in range(count):
            begin=at-518+round(num*(.53 if bass else .28)*RATE)
            for j in range(round(duration*RATE)):
                t=j/RATE
                ramp=min(t/.024,(duration-t)/.045,1)
                env=.5-.5*math.cos(math.pi*ramp)
                x=math.sin(math.tau*hz*t)
                audio[6*(begin+j)+index]=round(peak*x*env)
    return subprocess.check_output(["ffmpeg","-v","error","-nostdin","-f","s32le",
        "-ar","48000","-channel_layout","5.1(side)","-i","pipe:0","-c:a","dca",
        "-strict","-2","-b:a","768k","-f","dts","pipe:1"],input=audio.tobytes(),timeout=18)


def inspect_track(data):
    def read(*args):
        return subprocess.check_output(["ffmpeg","-v","error","-xerror","-f","dts",
            "-i","pipe:0",*args,"pipe:1"],input=data,timeout=16)
    pcm=array.array("h",read("-c:a","pcm_s16le","-f","s16le"))
    check(len(pcm)==16*RATE*6,"wrong duration or channel count")
    windows=[]
    for n,at in enumerate(MARKS):
        start=at-4800
        end=at+52800
        windows.append([max(map(abs,pcm[6*start+i:6*end:6])) for i in range(6)])
    raw=read("-c:a","copy","-f","spdif")
    return raw,windows,pcm


TRACK_PIN="5bbb5ce17e612e4ce0b587e3e3b2ea9f64f91a9048579b7180ac1feaf55e416c"
CHANNEL_PIN="a4c075588d31f987391062915da1c30442748a8c955ba9c8983a7a1d0d961e64"


@lru_cache(maxsize=1)
def track():
    data=encode()
    check(digest(data)==TRACK_PIN,"unexpected encoder or tone sequence")
    raw,windows,pcm=inspect_track(data)
    check(len(raw)==1500*2048 and digest(raw)==CHANNEL_PIN and all(
          raw[i:i+8]==bytes.fromhex("72f81f4e0b000020") for i in range(0,len(raw),2048)),
          "incorrect DTS core frame")
    previous=0
    for i,(row,ch,at) in enumerate(zip(windows,ORDER,MARKS)):
        check(row[ch]==(2068,2068,2068,1464,2068,397)[i] and
              all(v<=1 for k,v in enumerate(row) if k!=ch),"wrong channel or level")
        check(max(map(abs,pcm[previous:6*(at-4800)]))<=1,"extra sound")
        previous=6*(at+52800)
    check(max(map(abs,pcm[previous:]))<=1,"unverified tail")
    return raw
