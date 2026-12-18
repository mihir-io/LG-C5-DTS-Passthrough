"""One fixed 5.1, 48 kHz, 16-bit XLL test asset. No device access.

Frame syntax follows ETSI TS 102 114, sections 7 and 8. One frame per
core period, one channel set, no prediction or downmix. Independently
code the original waveform so the lossless result can be compared exactly
to the generator. The core-only control remains an independent fallback.
"""
from cue_sync import OUT, FF, run, TIMES, RATE, N, tone, sha, need, array, json
import binascii, struct
from functools import lru_cache

class Bits:
    def __init__(self):
        self.value=0
        self.n=0
    def put(self,width,v):
        need(0<=v<(1<<width),"field range")
        self.value=(self.value<<width)|v
        self.n+=width
    def pad(self,n):
        need(self.n<=n,"structure width")
        self.put(n-self.n,0)
    def bytes(self):
        need(self.n%8==0,"byte alignment")
        return self.value.to_bytes(self.n//8,"big")

def crc(data):
    check=binascii.crc_hqx(data,65535)
    return data+check.to_bytes(2,"big")

def lossless(samples):
    # Native channel order C L R Ls Rs LFE. 16-bit linear codes
    # for C. The other five channels all have zero allocation.
    b=Bits()
    b.put(1,0)
    b.put(6,0)
    b.put(4,0)
    b.put(4,15)
    b.put(5*8,0)
    words=struct.pack(">512H",*((s<<1)^(s>>15) for s in samples))
    b.put(8192,int.from_bytes(words,"big"))
    b.put(1,0)
    segment=crc(b.bytes())
    nav=crc((len(segment)-1).to_bytes(2,"big"))
    ch=Bits()
    ch.put(10,12)
    ch.put(4,5)
    ch.put(6,63)   # independent samples on all channels
    ch.put(5,15)
    ch.put(5,15)
    ch.put(4,12)   # 48 kHz
    ch.put(4,0)
    ch.put(4,0b1011)  # primary, no downmix, hierarchical, channel mask
    ch.put(6,63)
    ch.put(1,0)
    ch.put(6*4,0)
    ch.put(6*2,0)
    ch.pad(88)
    suffix=crc(ch.bytes())+nav+segment
    h=Bits()
    h.put(4,0)
    h.put(8,13)
    h.put(5,15)
    h.put(16,14+len(suffix)-1)
    h.put(4,0)
    h.put(4,0)
    h.put(4,9)
    h.put(5,15)
    h.put(2,1)
    h.put(1,0)
    h.put(5,5)
    h.pad(64)
    frame=bytes.fromhex("41a29547")+crc(h.bytes())+suffix
    need(len(frame)==1064,"XLL size")
    return frame

@lru_cache(maxsize=256)
def exss(length=1064,bits=16,descriptor_bytes=15):
    h=Bits()
    h.put(2,0)       # extension stream index
    h.put(1,0)       # short sizes
    h.put(8,31)
    h.put(16,32+length-1)
    h.put(1,1)
    h.put(2,2)       # reference clock
    h.put(3,0)       # 512 samples
    h.put(1,0)
    h.put(6,0)       # one presentation, one asset
    h.put(1,1)
    h.put(8,1)
    h.put(1,0)
    h.put(16,length-1)
    d=Bits()
    d.put(9,descriptor_bytes-1)
    d.put(3,0)
    d.put(3,0)
    d.put(5,bits-1)
    d.put(4,12)
    d.put(8,5)
    d.put(1,1)
    d.put(1,0)
    d.put(1,1)
    d.put(2,0)
    d.put(4,15)
    d.put(3,0)
    d.put(2,0)
    d.put(2,0)
    d.put(12,0x201)   # core substream and lossless extension
    d.put(16,length-1)
    d.put(1,1)        # synchronized, no smoothing delay
    d.put(4,0)
    d.put(5,0)
    d.put(1,0)
    d.put(16,0)
    d.put(3,0)
    d.pad(descriptor_bytes*8)
    h.put(d.n,d.value)
    h.put(1,1)        # backward-compatible core
    h.put(2,0)
    h.put(3,0)
    h.pad(25*8)
    return bytes.fromhex("6458202500")+crc(h.bytes())

def original():
    center=array.array("h",[0])*N
    for j,t in enumerate(TIMES):
        block=array.array("h",(round(v/65536) for v in tone(j)))
        start=round((t-4)*RATE)
        center[start:start+len(block)]=block
    return center

def build():
    ref=original()
    base=(OUT/"sync.dts").read_bytes()
    need(sha(base)=="d96f8fe5b2da5bf473bc2bd81f2da3994419ebbbae0d7f9cce0e038d711254b1","core reference")
    frames=[]
    for i in range(1500):
        core=base[i*1024:i*1024+1024]
        need(core[:4]==bytes.fromhex("7ffe8001"),"core boundary")
        frames.append(core+exss()+lossless(ref[i*512:i*512+512]))
    track=b"".join(frames)
    (OUT/"ma.dts").write_bytes(track)
    full=array.array("h",[0])*(6*N)
    full[2::6]=ref
    print("MA",len(track),sha(track),"reference",sha(full.tobytes()),flush=True)
    pcm=run(FF+["-xerror","-err_detect","crccheck+careful+explode","-f","dts","-i","ma.dts",
                "-map","0:a:0","-c:a","pcm_s16le","-f","s16le","pipe:1"])
    need(pcm==full.tobytes(),"not lossless")
    print("All 768000 samples per channel match")
if __name__=="__main__":build()
