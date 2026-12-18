"""Known non-silent C5 sync chirp on the LG input only. No gain controls."""
from fedora_source import checked,check,subprocess,source,STOCK,TRIAL,OUT,FILES,base64,zlib
from fedora_resident import once
from option_resident import PROFILES
from functools import lru_cache
import array
@lru_cache(maxsize=3)
def chirp(codec):
    check(codec in ("PCM","DTS","DTS_HD"),"codec")
    hd=codec=="DTS_HD"
    name,digest,_=FILES["DTS_HD" if hd else "DTS"]
    track=(OUT/(name+".dts")).read_bytes()
    check(checked(track)==digest,"sync track")
    def read(*args):
        return subprocess.check_output(["ffmpeg","-v","error","-nostdin","-xerror","-err_detect","crccheck+careful+explode",
            "-f","dts","-i","pipe:0","-frames:a","768",*args,"pipe:1"],input=track,timeout=15)
    pcm=array.array("h",read("-f","s16le"))
    check(len(pcm)==768*512*6,"source samples")
    center=pcm[672*512*6+2::6]
    check(1800<max(map(abs,center))<3250 and max(map(abs,center[:12000]))<13 and
          max(map(abs,center[27800:]))<13 and
          all(max(map(abs,pcm[672*512*6+i::6]))<12 for i in (0,1,3,4,5)),"chirp channel and level")
    if codec=="PCM":
        return array.array("h",(v for sample in center for v in (sample,sample))).tobytes()
    stride=32768 if hd else 2048
    b=read("-c:a","copy","-dtshd_rate","768000" if hd else "0","-f","spdif")[672*stride:]
    check(len(b)==96*stride,"nonempty clip")
    for i in range(0,len(b),stride):
        frame=b[i:i+stride]
        check(frame[:6]==bytes.fromhex("72f81f4e"+("1104" if hd else "0b00")),"carrier")
        if hd:
            ext=frame.find(bytes.fromhex("58642520"),24)
            check(frame[20:24]==bytes.fromhex("fe7f0180") and 24<ext<frame.find(bytes.fromhex("a2414795"),ext+4),"MA")
    return b

def audible(codec):
    raw=chirp(codec)
    reduced=PROFILES["speaker"][int(codec!="PCM")]
    b="CODEC=%r\nPIN=%r\nEDID=%r\nBT_EDID=%r\nDATA=%r\n"%(codec,checked(raw),STOCK if codec=="PCM" else TRIAL,
            reduced,base64.b64encode(zlib.compress(raw)).decode())
    b+=source("fedora_player.py")
    b=once(b,"def main():","""def main():
    global PERMIT""")
    b=once(b,'                if data!=b"K":break','''                if data==b"B" and not PERMIT and EDID!=BT_EDID:
                    PERMIT=time.monotonic()
                    break
                if data!=b"K":return False''')
    b=once(b,'            if time.monotonic()>=t:', '''            if time.monotonic()-start>=(3.75 if EDID==BT_EDID else 16):
                return EDID==BT_EDID
            if time.monotonic()>=t:''')
    b=once(b,'                if not good or dig!=EDID:break','''                if not good or dig!=EDID:
                    return good and EDID!=BT_EDID''')
    b=once(b,'if __name__=="__main__":main()', '''    return bool(PERMIT)
if __name__=="__main__":
    PERMIT=None
    if not main():sys.exit(0)
    due=time.monotonic()+6
    while time.monotonic()<due:
        if select.select([0],[],[],.055)[0]:
            data=os.read(0,1)
            if data==b"B" and not PERMIT:PERMIT=time.monotonic()
            elif data!=b"K":sys.exit(0)
        if not PERMIT:continue
        if time.monotonic()-PERMIT>1.80:break
        if link()!=BT_EDID:continue
        eld=Path("/proc/asound/card2/eld#0.0").read_text()
        if "LG TV SSCR2" not in eld or not re.search(r"eld_valid\\s+1",eld):continue
        if CODEC!="PCM" and not ("] DTS\\n" in eld and "] DTS-HD" in eld):continue
        EDID=BT_EDID
        msg("permit",round(time.monotonic()-PERMIT,3))
        main()
        break''')
    if codec=="PCM":b=once(b,"3.75 if EDID==BT_EDID","7.25 if EDID==BT_EDID")
    check(b.count('cmd=["aplay"')==1 and b.count("device()")==2 and "cset" not in b,"source scope")
    compile(b,"<audible chirp>","exec")
    return b.encode("ascii")
