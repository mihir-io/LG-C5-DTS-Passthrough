"""In-memory, read-only C5 audio diagnostic for the observed PCM idle route.
Uses only named audio status files. No mixer access, playback or mode changes.
Run with the device's Python in isolated, no-bytecode mode.
"""
import json
import os
import threading
import time

A="/proc/aaudio/processors/"
D="/proc/lgtv-driver/audio/"
clock=time.monotonic_ns
def check(ok):
    if not ok:
        raise ValueError("C5 diagnostic precondition changed")

def read(path):
    with open(path,"rb") as f:
        v=f.read(65536)
    check(0<len(v)<65536)
    return v

def lines(path):
    return read(path).decode("ascii").splitlines()

def instance(kind):
    names=[k for k in os.listdir(A+kind) if len(k)==8 and all(c in "0123456789abcdef" for c in k)]
    check(len(names)==1)
    return kind+"/"+names[0]

def data(name):
    with open(paths[name],"rb") as f:
        opened=clock()
        raw=f.read(8192)
        end=clock()
    check(all(s in raw.splitlines() for s in expect[name]))
    return opened,end

def state():
    h=lines(D+"hdmi")
    d=lines(D+"adec.p1")
    o=lines(D+"sndout")
    earc=o[o.index("[EARC]")+1:o.index("[BLUETOOTH]")]
    arc=o[o.index("[ARC]")+1:o.index("[EARC]")]
    check(set(h)>={"HDMIConnected=1","AudioData=1","Codec=PCM","SamplingRate=48000"})
    check(set(d)>={"Connect=HDMI_PORT3","CurCodec=PCM","SrcChannel=2","Start=1"})
    check(set(arc)>={"Connect=1","Open=1","OutputCodec=Pass-Through"})
    check(set(earc)>={"EArcOnOff=On","Set_type=2","Codec_type=1","Channel_num=2"})
    return {"hdmi":h[:4],"adec":[s for s in d if s.startswith(("Connect=","Start=","CurCodec=","SrcChannel="))],
            "arc_mute":next(s for s in arc if s.startswith("Mute=")),
            "earc":[s for s in earc if s],"clock_ns":clock()}

def trial(first,other):
    # A brief overlap after a successful read distinguishes an open-file
    # lock from communication time. Never wait for B while keeping A open.
    ready=threading.Event()
    go=threading.Event()
    out=[]
    def reader():
        ready.set()
        if go.wait(.5):
            start=clock()
            opened,end=data(other)
            out.append((start,opened,end))
    w=threading.Thread(target=reader,daemon=True)
    w.start()
    check(ready.wait(.5))
    with open(paths[first],"rb") as f:
        raw=f.read(8192)
        check(all(s in raw.splitlines() for s in expect[first]))
        mark=clock()
        go.set()
        time.sleep(.004)
        before_close=clock()
    after_close=clock()
    w.join(1)
    check(len(out)==1)
    start,opened,end=out[0]
    return [first,other]+[(t-mark)//1000 for t in (start,opened,end,before_close,after_close)]

build="516afa55cb3c61ad6c075d288439df6573ad267e"
check(os.uname().release=="5.4.268-329.ptl4tv.5" and bytes.fromhex(build) in read("/sys/kernel/notes"))
before=state()
src=instance("dsp0/hdmi1")
sink=instance("dsp1/output_arc")
decoder=instance("dsp0/decoderbin")
paths={"hdmi":A+src+"/prop","output":A+sink+"/prop","sndout":D+"sndout","adec":D+"adec.p1"}
expect={"hdmi":[b"hdmi-port=(int)3",b"sampling-freq=(int)48000",b"start=(int)1"],
        "output":[b"output-channels=(int)2"],"sndout":[b"EArcOnOff=On",b"[ARC]",b"[EARC]"],
        "adec":[b"Connect=HDMI_PORT3",b"CurCodec=PCM"]}
baseline={}
for key in paths:
    entries=[]
    for j in range(3):
        t=clock()
        x,y=data(key)
        entries.append([(x-t)//1000,(y-t)//1000])
        time.sleep(.012)
    baseline[key]=entries
trials=[]
for i in range(3):
    for a,b in [("hdmi","output"),("hdmi","sndout"),("output","hdmi"),("output","adec")]:
        trials.append(trial(a,b))
        time.sleep(.035)
after=state()
report={"build":build, "timeout_parameter":int(read("/sys/module/aud/parameters/audio_imc_sync_timeout")),
        "before":before,"after":after,"input":src,"output":sink,"decoder":decoder,
        "decoder_fields":[s for s in lines(A+decoder+"/prop") if s.startswith(("decoder-uid=","dec-id="))],
        "baseline_open_read_us":baseline, "pair_columns":["held","second","begin_us","opened_us",
        "read_done_us","close_begin_us","close_end_us"], "pairs":trials}
print(json.dumps(report))
