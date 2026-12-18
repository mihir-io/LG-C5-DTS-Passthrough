"""A short scripted sequence on the LG ALSA endpoint. No player installation or volume changes."""
from fedora_source import source,checked,pack,TRIAL,subprocess,check,zlib,base64
from fast_probe import active,probe,sys,once,re
from dwell_owner import extended
from fedora_probe import build
from functools import lru_cache

# Position is measured in complete compressed frames. Resume uses the position
# after the last successful write, and seek changes position in the silent loop.
PLAN=(("DTS_HD","start",7.6),("DTS_HD","resume",4.8),("DTS_HD","seek",5.4),
      ("PCM","start",4.6),("MAT","start",6.1),("DTS","start",6.4),
      ("DTS","resume",4.8),("DTS","seek",5.5),("DTS_HD","start",5.7),
      ("MAT","start",6.2),("PCM","start",4.5),("DTS","start",6.5))

@lru_cache(maxsize=1)
def truehd():
    def convert(*args,b=None):
        return subprocess.check_output(["ffmpeg","-v","error","-xerror",*args,"pipe:1"],input=b,timeout=16)
    raw=convert("-f","lavfi","-i","anullsrc=r=48000:cl=5.1","-t","8","-c:a","truehd","-strict","-2","-f","truehd")
    pcm=convert("-f","truehd","-i","pipe:0","-f","s32le",b=raw)
    check(len(pcm)==48000*8*6*4 and not any(pcm),"silent TrueHD")
    data=convert("-f","truehd","-i","pipe:0","-c","copy","-f","spdif",b=raw)
    check(len(data)==399*61440 and all(data[i:i+8]==bytes.fromhex("72f81f4e1600f0ef") for i in range(0,len(data),61440)),
          "invalid TrueHD transport")
    return data

def mixed_program(fmt):
    check(fmt==PLAN[0][0],"input")
    clips={}
    for k,step in (("DTS",2048),("DTS_HD",32768),("MAT",61440),("PCM",2048)):
        b=truehd() if k=="MAT" else pack(k)
        clips[k]=(checked(b),step,base64.b64encode(zlib.compress(b)).decode())
    s="EDID=%r\nPLAN=%r\nCLIPS=%r\n"%(TRIAL,PLAN,clips)+source("fedora_player.py")
    s=once(s,'    if CODEC!="PCM":','''    if CODEC=="MAT":
        must("] MLP (Dolby TrueHD)" in eld,"no TrueHD capability")
    if CODEC!="PCM":''')
    s=once(s,'    hd=CODEC=="DTS_HD"','''    hd=CODEC in ("DTS_HD","MAT")
    global CURSOR
    offset=CURSOR*STRIDE
    must(0<=offset<len(raw) and len(raw)%STRIDE==0,"frame position")
    raw=raw[offset:]+raw[:offset]''')
    s=once(s,"zero=bytes(len(raw)//32)","zero=bytes(3*STRIDE)")
    s=once(s,'        msg("ready",[CODEC,p.pid,spec.splitlines(),aes(),link(),PIN])',
         '''        msg("ready",[CODEC,p.pid,spec.splitlines(),aes(),link(),PIN])
        msg("position",[ACTION,CURSOR,round(time.monotonic()-ORIGIN,4)])''')
    s=once(s,'            if time.monotonic()>=t:', '''            if time.monotonic()-start>=SPAN:
                return True
            if time.monotonic()>=t:''')
    s=once(s,'        msg("done",','''        CURSOR=(CURSOR+3*stats[0])%(len(raw)//STRIDE)
        msg("done",''')
    s=once(s,'if __name__=="__main__":main()', '''        must(p.returncode==0 and read_pcm("status").strip()=="closed" and aes()==[4,130,0,2],"source close")
if __name__=="__main__":
    ORIGIN=time.monotonic()
    prev=None
    for CODEC,ACTION,SPAN in PLAN:
        PIN,STRIDE,DATA=CLIPS[CODEC]
        if ACTION=="start":CURSOR=0
        else:
            must(prev==CODEC and CODEC in ("DTS","DTS_HD"),"navigation scope")
            if ACTION=="resume":
                wait=time.monotonic()+2.3
                while time.monotonic()<wait:
                    if select.select([0],[],[],.14)[0] and os.read(0,1)!=b"K":sys.exit(0)
            elif ACTION=="seek":CURSOR=(CURSOR+48)%96
        if prev:
            if not select.select([0],[],[],1.5)[0] or os.read(0,1)!=b"K":break
        if not main():break
        prev=CODEC
    msg("finished",round(time.monotonic()-ORIGIN,4))''')
    check("updateEdid" not in s and s.count('cmd=["aplay"')==1,"source scope")
    compile(s,"<short mixed sequence>","exec")
    return s.encode("ascii")
def mixed_observer():
    s=build(PLAN[0][0]).decode("ascii")
    s=once(s,"select.select([rd],[],[],51)","select.select([rd],[],[],124)")
    s=once(s,"watch_route(r,4 if CODEC==\"PCM\" else 9)","watch_route(r,94)")
    s=once(s,"row[0]-r[\"signal\"][-1][0]>=630000","row[0]-r[\"signal\"][-1][0]>=355000")
    check("setSystemSettings" not in s and "updateEdid" not in s,"observer")
    compile(s,"<mixed audio>","exec")
    return s.encode("ascii")
def run(pipe,pin,tag,n):
    check(re.fullmatch("mixed[0-9]+",tag),"tag")
    active(n,extended)
    probe(pipe,pin,tag,PLAN[0][0],"mixed",n,observer=mixed_observer(),player_factory=mixed_program)
if __name__=="__main__":run(*sys.argv[1:])
