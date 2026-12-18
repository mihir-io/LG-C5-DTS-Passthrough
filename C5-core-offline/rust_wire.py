"""Transport and field extraction only. Included verbatim by the TV controller."""
import os, hashlib, json, base64, subprocess, zlib, select

def rs_link(s):
    m=s["menu"]
    p=s["sample"]
    state=s["state"]
    info=s["info"]
    return dict(links=[hashlib.sha256(bytes.fromhex(x)).hexdigest() for x in s["ports"]],
        activation=state["arcActivation"],profile=state["arcProfile"],device=state["audioDeviceType"],
        capabilities=state["earcCapability"],receiver_port=info["arcHDMIPort"],
        receiver=info["earcSADs"],model=s["model"],menu=[m[k] for k in
            ("soundOutput","soundOutputDigital","eArcSupport","inputAudioFormatHDMI3","simplinkEnable")],
        arc_on=p["arc_on"],earc=p["outputs"][3][0],output=p["outputs"][2][:3],optical=p["outputs"][1][:3])

def rs_start(mode):
    b=zlib.decompress(base64.b64decode(RS_DATA,validate=True))
    if hashlib.sha256(b).hexdigest()!=RS_PIN:
        raise ValueError("Rust payload digest")
    fd=os.memfd_create("c5-audio-supervisor",os.MFD_CLOEXEC)
    try:
        with os.fdopen(os.dup(fd),"wb") as f:
            f.write(b)
        os.lseek(fd,0,os.SEEK_SET)
        return subprocess.Popen(["/proc/self/fd/%d"%fd,mode],pass_fds=(fd,),stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0)
    finally:
        os.close(fd)

def rs_send(p,raw):
    data=memoryview(raw)
    while data:
        n=os.write(p.stdin.fileno(),data)
        if n<=0:raise ValueError("Rust pipe")
        data=data[n:]

class Native:
    def __init__(self,r):
        self.p=rs_start("--live")
        self.report=r["rust"]=dict(pin=RS_PIN,calls=0,events=[])
        self.renew=False
        self.last=None
    def send(self,owner,op,allowed,**fields):
        if self.p.poll() is not None:raise ValueError("Rust supervisor unavailable")
        at=CLOCK()
        msg=dict(fields,owner=owner,op=op,at=at)
        raw=json.dumps(msg,separators=(",",":")).encode("ascii")+b"\n"
        if len(raw)>196608:raise ValueError("Rust request too large")
        rs_send(self.p,raw)
        if not select.select([self.p.stdout],[],[],.4)[0]:raise ValueError("Rust timeout")
        line=self.p.stdout.readline(2048)
        if not line.endswith(b"\n"):raise ValueError("Rust control ended")
        ans=json.loads(line)
        self.report["calls"]+=1
        key=(op,ans["action"])
        if op!="stats" and (key!=self.last or op not in ("frame","route","menu","candidate")):
            self.report["events"].append([at,op,ans])
            self.last=key
            if len(self.report["events"])>1600:del self.report["events"][:300]
        if ans["action"] not in allowed:raise ValueError("Rust "+op+" "+str(ans.get("reason",ans["action"])))
        if "renew" in ans:self.renew=ans["renew"]
        return ans
    def finish(self):
        try:
            self.p.stdin.close()
            self.report["exit"]=self.p.wait(timeout=.45)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.report["exit"]=self.p.wait(timeout=.45)
        finally:
            self.p.stdout.close()
