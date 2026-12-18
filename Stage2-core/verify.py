"""Check the short silent DTS core file and all IEC 61937 packets before staging."""
from pathlib import Path
import hashlib, json, struct, subprocess as sp
p = Path(__file__).resolve().parent
def check(x, desc):
    if not x:
        raise ValueError(desc)
d, iec = [(p / name).read_bytes() for name in ['silent.dts', 'silent.iec']]
check(len(d)==750*1024 and len(iec)==750*2048, 'size')
for n in range(750):
    frame=d[1024*n:1024*n+1024]
    check(frame[:4]==bytes.fromhex('7ffe8001'), 'core sync')
    check(((frame[4]&1)<<6 | frame[5]>>2)==15, '512 samples')
    check(((frame[5]&3)<<12 | frame[6]<<4 | frame[7]>>4)==1023, 'frame length')
    burst=iec[2048*n:2048*n+2048]
    check(struct.unpack('<4H',burst[:8])==(0xf872,0x4e1f,11,8192), 'type I header')
    check(burst[8:1032:2]==frame[1::2] and burst[9:1032:2]==frame[::2], 'core payload')
    check(not any(burst[1032:]),'pad')
pcm=sp.check_output(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(p/'silent.dts'),'-f','f32le','pipe:1'])
check(len(pcm)==48000*8*6*4 and all(v[0]==0.0 for v in struct.iter_unpack('<f',pcm)),'nonzero decoded sample')
print(json.dumps(dict(coreSHA256=hashlib.sha256(d).hexdigest(),iecSHA256=hashlib.sha256(iec).hexdigest(),frames=750,verifiedSilentSamples=len(pcm)//4,burstType=11,burstBytes=2048,coreFrameBytes=1024,samplesPerFrame=512)))
