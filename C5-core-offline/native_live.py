"""Workstation orchestration only. The C5 receives one native program and the pinned driver."""
from native_tv import command,package,driver,inspect,build
from hashlib import sha256
import json,queue,subprocess,threading,time
from arc_live import resume_nhk
from fedora_source import Peer,program
from arc_stock import fedora_endpoint
from advert_fedora import observe
from fedora_probe import TRIAL,STOCK,LINK,safe_input
from firmware import check

def source(codec):
    raw=fedora_endpoint(program(codec).decode("ascii"))
    compile(raw,"<silent Fedora>","exec")
    return Peer(codec,raw.encode("ascii"))

def live(pipe,pin,tag,codec):
    check(codec in ("DTS","DTS_HD"),"codec")
    dest=build.OUT/(tag+".json")
    check(not dest.exists(),"new capture name")
    binary=package()
    before=inspect(pipe,pin,tag+"-pre")
    check(before["snapshot"]["enhanced"] and before["sources"]==[True,True],"OREI source setup")
    cmd,data=command(pipe,pin,"--c5-trial",binary,driver())
    tv=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    events=queue.Queue()
    rec={"image":sha256(binary).hexdigest(),"codec":codec,"events":[],"peers":[],"errors":[]}
    def read():
        try:
            for line in tv.stdout:
                v=json.loads(line)
                rec["events"].append(v)
                events.put(v)
        finally:events.put(None)
    monitor=threading.Thread(target=read,daemon=True)
    monitor.start()
    player=None
    def send(s):
        tv.stdin.write(s.encode("ascii")+b"\n")
        tv.stdin.flush()
    try:
        tv.stdin.write(data)
        tv.stdin.flush()
        started=time.monotonic()
        next_beat=0
        while time.monotonic()-started<155:
            try:v=events.get(timeout=.13)
            except queue.Empty:v={}
            if v is None:break
            if v:print("C5",str(v)[:218],flush=True)
            if v.get("request")=="source":
                check(player is None and observe()["digest"]==TRIAL,"source EDID")
                player=source(codec)
                kind,ready=player.q.get(timeout=6)
                check(kind=="ready" and ready[0]==codec and ready[4]==TRIAL and ready[3]==[6,130,0,14 if codec=="DTS_HD" else 2],"source readback")
                player.send(b"K")
                send(codec)
                next_beat=time.monotonic()+.35
            if v.get("request")=="stop" and player is not None:
                info=player.close()
                rec["peers"].append(info)
                player=None
                send("stopped")
            if v.get("stock"):break
            if player:
                if time.monotonic()>=next_beat:
                    check(player.proc.poll() is None,"source exited")
                    player.send(b"K")
                    send("tick")
                    next_beat=time.monotonic()+.35
                while not player.q.empty():
                    kind,x=player.q.get_nowait()
                    check(kind=="sample" and x[1] and x[2]==TRIAL,"lost source clock")
        else:raise ValueError("live deadline")
    except Exception as e:rec["errors"].append(str(e)[:150])
    finally:
        if player is not None:
            try:rec["peers"].append(player.close())
            except Exception as e:rec["errors"].append(str(e)[:110])
        try:tv.stdin.close()
        except OSError:pass
        try:
            rec["exit"]=tv.wait(timeout=95)
            monitor.join(2)
            rec["stderr"]=tv.stderr.read().decode("ascii","replace")[-280:]
        finally:
            try:rec["nhk"]=resume_nhk()
            finally:
                with dest.open("x") as f:json.dump(rec,f,indent=2)
        print("end",rec["exit"],rec["stderr"],rec["errors"],"NHK",rec["nhk"][1]>rec["nhk"][0],flush=True)
        inspect(pipe,pin,tag+"-post")
    verify(rec)
    return rec

def verify(rec):
    check(not rec["errors"] and rec["exit"]==0 and not rec["stderr"],"session exit")
    e=rec["events"]
    check(e[-1]==dict(stock=True,driver_absent=True,result=None,model_guard=True),"restoration")
    peers=rec["peers"]
    passed=[v for v in e if "verified" in v]
    check(len(peers)==len(passed)==1 and rec["nhk"][1]>rec["nhk"][0],"stream count")
    for p,t in zip(peers,passed):
        samples=[s for k,s in p["events"] if k=="sample"]
        check(p["exit"]==0 and len(samples)>=5 and all(s[1] and s[2]==TRIAL for s in samples)
            and samples[-1][3]>samples[0][3] and p["events"][-1][0]=="done" and p["events"][-1][1][0]==0,"Fedora output")
        check(t["verified"]==rec["codec"] and t["steady_us"]>=2_300_000 and t["count"]==1 and
              t["start"]<t["callback"]<=t["since"] and t["hz"]==("48000" if rec["codec"]=="DTS" else "192000"),"C5 callback evidence")
