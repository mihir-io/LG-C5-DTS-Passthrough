"""24-bit 5.1 MA comparison asset. Encode the correction to the fixed-point
core reconstruction, in two blocks of 256 samples per frame."""
from ma_audio import Bits,crc,exss
from cue_sync import RATE,N,OUT,FF,run,tone,TIMES,array,sha,need,subprocess

def source24():
    c=array.array("i",[0])*N
    for j,t in enumerate(TIMES):
        block=array.array("i",(round(v/256) for v in tone(j)))
        start=round((t-4)*RATE)
        c[start:start+len(block)]=block
    return c

def interleave(center):
    pcm=array.array("i",[0])*(6*N)
    pcm[2::6]=array.array("i",(v<<8 for v in center))
    return pcm.tobytes()

def core24():
    src=array.array("i",[0])*(6*N)
    for j,t in enumerate(TIMES):
        w=tone(j)
        start=round((t-4)*RATE)-518
        src[6*start+2:6*(start+len(w))+2:6]=w
    subprocess.run(FF+["-f","s32le","-ar","48000","-channel_layout","5.1(side)","-i","pipe:0",
        "-c:a","dca","-strict","-2","-b:a","1509k","-f","dts","ma24-core.dts"],
        input=src.tobytes(),check=True,cwd=OUT,timeout=30)
    raw=(OUT/"ma24-core.dts").read_bytes()
    need(len(raw)==2012*1500 and all(raw[2012*i:2012*i+4]==b"\x7f\xfe\x80\x01" for i in range(1500)),
         "unexpected core encoding")
    pcm=array.array("i",run(FF+["-flags","+bitexact","-f","dts","-i","ma24-core.dts","-c:a",
                                  "pcm_s32le","-f","s32le","pipe:1"]))
    need(len(pcm)==6*N and all(not any(pcm[i::6]) for i in (0,1,3,4,5)),"non-center core")
    need(all((s&255)==0 for s in pcm[2::6]),"core precision")
    return raw,array.array("i",(s>>8 for s in pcm[2::6]))

def segment(residual,second):
    codes=[(s<<1)^(s>>31) for s in residual]
    width=max(codes).bit_length()
    if width==1:width=2
    need(len(codes)==256 and width<=24,"residual width")
    b=Bits()
    if second:b.put(1,0)
    b.put(1,0)
    b.put(6,0)
    for ch in range(6):
        if not second:b.put(5,0)
        b.put(5,width-1 if not ch and width else 0)
    if width:
        for x in codes:b.put(width,x)
    b.pad((b.n+7)//8*8)
    return b.bytes()

def xll(residual):
    segs=[segment(residual[:256],False),segment(residual[256:],True)]
    sb=max(len(s)-1 for s in segs).bit_length()
    nav=Bits()
    for s in segs:nav.put(sb,len(s)-1)
    nav.pad((nav.n+7)//8*8)
    ch=Bits()
    ch.put(10,15)
    ch.put(4,5)
    ch.put(6,0)      # six residual-coded channels
    ch.put(5,23)
    ch.put(5,23)
    ch.put(4,12)
    ch.put(4,0)
    ch.put(4,11)
    ch.put(6,63)
    ch.put(1,0)
    ch.put(36,0)
    ch.pad(112)
    body=crc(ch.bytes())+crc(nav.bytes())+b"".join(segs)
    hlen=14
    fs=(hlen+len(body)+3)//4*4
    h=Bits()
    h.put(4,0)
    h.put(8,hlen-1)
    h.put(5,15)
    h.put(16,fs-1)
    h.put(4,0)
    h.put(4,1)
    h.put(4,8)
    h.put(5,sb-1)
    h.put(3,0)
    h.put(5,5)
    h.pad(64)
    return (bytes.fromhex("41a29547")+crc(h.bytes())+body).ljust(fs,b"\0")

def build():
    center=source24()
    core,approx=core24()
    residual=array.array("i",(x-y for x,y in zip(center,approx)))
    sizes=[]
    with (OUT/"ma24.dts").open("wb") as f:
        for i in range(1500):
            packet=xll(residual[512*i:512*i+512])
            f.write(core[2012*i:2012*(i+1)]+exss(len(packet),24,14)+packet)
            sizes.append(len(packet)+2044)
    raw=(OUT/"ma24.dts").read_bytes()
    print("packet sizes",min(sizes),max(sizes),"bitrate",len(raw)//2,flush=True)
    src=interleave(center)
    dst=run(FF+["-xerror","-err_detect","crccheck+careful+explode","-f","dts","-i","ma24.dts",
         "-c:a","pcm_s32le","-f","s32le","pipe:1"])
    need(len(src)==len(dst),"duration")
    print("decoded",sha(dst),"source",sha(src),"match",src==dst)
    need(src==dst,"samples")
    return sizes

if __name__=="__main__":build()
