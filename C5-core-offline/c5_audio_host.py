"""Host side for the C5 read-only audio binding. No persistent TV files."""
import json
import sys
import subprocess
from pcm_interrupt import ssh,ROOT,source

SCOPE=r"""
import struct,stat
system_check()
p=preview()["samples"][-1]
print(json.dumps(p))
def match(name):
    return re.search("^(?:a?u?imc|snd|adec|a?audio|aud|dsp|earc|hdmi|ablind|a?uimc|alsa|lg_audio)",name,re.I)
def names(path):
    return sorted(os.listdir(path)) if os.path.isdir(path) else []
print(struct.calcsize("P")*8,"bit process",os.uname().machine)
print("control files",names("/dev/snd"))
print("audio nodes",[x for x in names("/dev") if match(x)])
print("LG audio nodes",[x for x in names("/dev/lg") if match(x)])
print("IMC nodes",[(x,os.path.basename(os.path.realpath("/sys/dev/char/"+x)))
                   for x in names("/sys/dev/char") if x.startswith(("241:","242:"))])
print("LG sound classes",[x for x in names("/sys/class") if match(x)])
print("UMI options",[(x,lines("/sys/module/aud/parameters/"+x))
                      for x in ("uimc_major","ablind_major")])
print("audio device paths",[(x,os.path.realpath("/dev/"+x)) for x in names("/dev")
      if re.search("imc|aaudio|ade[co]|blind",x,re.I)])
print("alsa",names("/proc/asound/card0"))
print("audio modules",[x for x in names("/sys/module") if match(x)])
print("audio libs",[x for x in names("/usr/lib") if re.search(r"(?i)^(?:lib(?:alsa|asound|a?uimc|aimc|aaudio|lg.*aud|aud.*hal|hal.*aud))",x)])
for d in ("/run","/tmp","/dev/shm"):
    print(d,os.path.realpath(d),[s.split()[2:4] for s in lines("/proc/mounts") if s.split()[1]==os.path.realpath(d)])
"""

LIBS=r"""
system_check()
for path in ("/usr/lib","/lib","/usr/lib/hal","/usr/bin"):
    if not os.path.isdir(path):continue
    print(path,sorted(x for x in os.listdir(path) if re.search("audio|imc|asound|earc|hal.*(av|media)|^lib(?:aud|aout|avhal|um[iI])|alsa|sound|ablind",x,re.I)))
print([s for s in lines("/proc/devices") if re.search(r"sound|aud|imc|blind",s,re.I)])
print([s for s in lines("/proc/misc") if re.search(r"sound|aud|imc|blind",s,re.I)])
print("alsa card",lines("/proc/asound/card0/id"))
"""

COLLECT=r"""
import stat,zlib,sys,struct
system_check()
nodes=[]
for n in os.listdir("/dev"):
    s=os.lstat("/dev/"+n)
    if stat.S_ISCHR(s.st_mode) and os.major(s.st_rdev) in (241,242):
        nodes.append([n,os.major(s.st_rdev),os.minor(s.st_rdev)])
buf=sys.stdout.buffer
buf.write(json.dumps(nodes).encode()+b"\n")
for name in audio_files:
    with open("/usr/lib/"+name,"rb") as f:
        data=f.read(16777216)
    require(data.startswith(b"\x7fELF") and len(data)<16777216,"file type")
    blob=zlib.compress(data,1)
    buf.write(struct.pack("<I",len(blob))+hashlib.sha256(data).digest()+blob)
"""

def get_inputs(pipe,pin,files):
    import hashlib,struct,io,zlib
    script=source("pcm_observe.py")+"\naudio_files="+repr(files)+"\n"+COLLECT
    blob=subprocess.check_output(ssh(pipe,pin),input=script.encode(),timeout=22)
    f=io.BytesIO(blob)
    print(json.loads(f.readline()))
    dest=ROOT/"inputs"/"audiolibs"
    dest.mkdir(exist_ok=True)
    for name in files:
        size,=struct.unpack("<I",f.read(4))
        digest=f.read(32)
        raw=zlib.decompress(f.read(size))
        if hashlib.sha256(raw).digest()!=digest:raise ValueError("hash")
        path=dest/name.rsplit("/",1)[-1]
        if path.exists():
            if path.read_bytes()!=raw:raise ValueError("different original")
        else:
            with path.open("xb") as out:out.write(raw)
        print(name,len(raw),digest.hex())
    if f.read():raise ValueError("unexpected bytes")

def native(pipe,pin):
    import base64,hashlib,zlib
    from datetime import datetime,timezone
    dest=ROOT/"build"/"c5-card"
    meta=json.loads((dest/"manifest.json").read_text())
    binary=(dest/"c5-card").read_bytes()
    sha=hashlib.sha256(binary).hexdigest()
    if sha!=meta["sha256"] or meta["callbacks"]!=["card_mute",None,"card_route",None,
                    "card_stop",None,"card_query",None,None]:raise ValueError("not the read-only adapter")
    for name,digest in meta["files"].items():
        if hashlib.sha256((ROOT/name).read_bytes().replace(b"\r\n",b"\n")).hexdigest()!=digest:
            raise ValueError("changed input "+name)
    script=source("pcm_observe.py")+source("card_capture.py")
    if "cset" in script:raise ValueError("not read-only")
    text=base64.b64encode(zlib.compress(binary,6))
    code=script+"import base64,zlib\ncard_capture(zlib.decompress(base64.b64decode(%r)),%r)\n"%(text,sha)
    ev=json.loads(subprocess.check_output(ssh(pipe,pin),input=code.encode("ascii"),timeout=17))
    ev["read_utc"]=datetime.now(timezone.utc).isoformat()
    print({k:v for k,v in ev.items() if k not in ("before","after","stock")})
    if not (ev.get("removed") and ev.get("stable") and ev.get("agrees")
            and ev["native"]["code"]==0 and ev["native"]["cause"]==1):raise ValueError("verification")
    (dest/"capture.json").write_text(json.dumps(ev,indent=2)+"\n",encoding="ascii")

LG_INTERFACE=r"""
import stat
system_check()
for n in ("audio_uimc","adec0"):
    info=os.stat("/dev/lg/"+n)
    if stat.S_ISCHR(info.st_mode):print(n,os.major(info.st_rdev),os.minor(info.st_rdev))
print("LG audio files", [n for n in os.listdir("/usr/lib") if re.match("lib(?:hal|dile|lg|hma|vdec|media|audi|alsa)|.*adec",n,re.I)
    and os.path.isfile("/usr/lib/"+n) and not os.path.islink("/usr/lib/"+n)])
for path in ("/usr/lib","/usr/lib/alsa-lib","/usr/lib/gstreamer-1.0","/usr/bin"):
    if not os.path.isdir(path):continue
    for n in sorted(os.listdir(path)):
        if not re.search(r"(?i)audio|adec|aenc|imc|^lib(?:lg|hal|dile|umi|hma|media|asound|avhal|aud|gstomx|avp|gststarfish|bsp)|alsa",n):continue
        full=path+"/"+n
        info=os.lstat(full)
        if not stat.S_ISREG(info.st_mode) or info.st_size>12000000:continue
        with open(full,"rb") as f:data=f.read(12000000)
        found=re.findall(rb"/dev/lg/(?:audio|adec)[a-z0-9_]*|[a-z0-9_]{0,35}(?:uimc|aimc_|decoder[-_]uid|_imc_)[a-z0-9_]{0,40}",data,re.I)
        if found:print(full,len(data),[s.decode("ascii") for s in sorted(set(found))[:20]])
"""

DECODER=r"""
system_check()
before=preview()["samples"][-1]
names=[]
status={}
for line in lines(AUDIO+"adec.p1"):
    key,sep,val=line.partition("=")
    if sep and re.fullmatch(r"[\w. ()-]{1,50}",key):
        names.append(key)
        if re.fullmatch(r"(?:Connect|CurCodec|UserCodec|Start|DecoderUID|DecoderId|DecId|UID)",key,re.I):
            status[key]=val[:40]
ctl=subprocess.check_output([MIXER,"-c","0","cget","numid=34"],
        stdin=subprocess.DEVNULL,timeout=.4).decode("ascii").strip().splitlines()
require(ctl[0]=="numid=34,iface=MIXER,name='Adec1 Info'","different control")
props=lines(DSP+"processors/dsp0/decoderbin/"+before["decoder"].split("_")[-1]+"/prop")
ids=[l for l in props if l.startswith(("decoder-uid=","workerbin-uid=","dec-id="))]
after=snapshot()
require(identity(before)==identity(after) and observed(before)==observed(after) and
        before["underflow"]==after["underflow"],"changing source")
print(json.dumps(dict(before=before,after=after,fields=names,values=status,
    header=ctl[:2],lengths=[len(x) for x in ctl[2:]],ids=ids,build=BUILD)))
"""

def run(pipe,pin,mode):
    if mode=="native":return native(pipe,pin)
    if mode=="audio-libs":
        return get_inputs(pipe,pin,("libdile_audio_direct.so.1","libaudcommon.so.1","libumi.so.1"))
    if mode=="gst-audio":
        return get_inputs(pipe,pin,("gstreamer-1.0/libgstlgaudiodec.so","gstreamer-1.0/libgstlgaudiosink.so"))
    if mode=="lg-audio":
        return get_inputs(pipe,pin,("libaabase.so.1","libaa.so.2"))
    if mode in ("decoder","stock"):
        from datetime import datetime,timezone
        code=source("pcm_observe.py")+(DECODER if mode=="decoder" else
            source("card_stock.py")+"\nprint(json.dumps(stock()))\n")
        ev=json.loads(subprocess.check_output(ssh(pipe,pin),input=code.encode(),timeout=12))
        ev["read_utc"]=datetime.now(timezone.utc).isoformat()
        print({k:v for k,v in ev.items() if k not in ("before","after","stock")})
        for m in ev.get("stock",[]):print(m["name"],m["size"],m["entries"],m["vermagic"])
        (ROOT/"build/c5-card"/(mode+".json")).write_text(json.dumps(ev,indent=2)+"\n")
        return
    code=source("pcm_observe.py")+{"scope":SCOPE,"libs":LIBS,"lg":LG_INTERFACE}[mode]
    rc=subprocess.run(ssh(pipe,pin),input=code.encode("ascii"),timeout=12)
    rc.check_returncode()

if __name__=="__main__":run(*sys.argv[1:])
