"""C5 diagnostic on a short stdin exchange. All status files are read-only.
No mixer writes, service calls, probes of other processes or sound generation.
"""
import os
import sys
import time

def read(path):
    with open(path,"rb") as f:
        return f.read(65536)

def check(v):
    if not v: raise ValueError("timing baseline changed")

D="/proc/lgtv-driver/audio/"
A="/proc/aaudio/"
check(os.uname().release=="5.4.268-329.ptl4tv.5")
check(bytes.fromhex("516afa55cb3c61ad6c075d288439df6573ad267e") in read("/sys/kernel/notes"))
def sample():
    h=read(D+"hdmi").splitlines()
    check({b"HDMIConnected=1",b"Codec=PCM",b"SamplingRate=48000",b"AudioData=1"}<=set(h))
    s=read(D+"sndout")
    a=s.split(b"[ARC]")[1].split(b"[EARC]")[0].splitlines()
    e=s.split(b"[EARC]")[1].split(b"[BLUETOOTH]")[0].splitlines()
    check({b"Open=1",b"Connect=1",b"OutputCodec=Pass-Through",b"Mute=0"}<=set(a))
    check({b"EArcOnOff=On",b"Set_type=2",b"Codec_type=1",b"Channel_num=2"}<=set(e))
    check(b"mute-output=(bool)false" in read(A+"processors/dsp1/outctrlbin/032e0002/prop").splitlines())
    return int(next(x for x in e if x.startswith(b"Underflow=")).split(b"=")[1])

initial=sample()
print("READY",initial,flush=True)
for i in range(80):
    check(input()=="Q "+str(i))
    t=time.monotonic_ns()
    if i>=16: check(sample()==initial)
    print("R",i,(time.monotonic_ns()-t)//1000,flush=True)
print("DONE",sample(),flush=True)
