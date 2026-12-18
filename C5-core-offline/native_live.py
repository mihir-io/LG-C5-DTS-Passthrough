"""Workstation orchestration only. The C5 receives one native program and the pinned driver."""
from native_tv import command,package,driver,inspect,build
from hashlib import sha256
import json,queue,subprocess,threading,time
from arc_live import resume_nhk, controls
from arc_limit import inputs, check_sources
from arc_stock import source_program
from fedora_source import Peer,program
from arc_stock import fedora_endpoint
from advert_fedora import observe
from fedora_probe import TRIAL,STOCK,LINK,safe_input
from firmware import check

def source(codec,direct=None,toggle=False):
    if direct:return Peer(codec,source_program(codec,direct.plan))
    if toggle:
        from fast_probe import reopen
        body=reopen(codec,500).decode("ascii")
        line='            eld=Path("/proc/asound/card2/eld#0.0").read_text()'
        check(body.count(line)==1,"reopen helper changed")
        body=body.replace(line,'            eld=TV_ELD.read_text()')
    else:body=program(codec).decode("ascii")
    raw=fedora_endpoint(body)
    compile(raw,"<silent Fedora>","exec")
    return Peer(codec,raw.encode("ascii"))

def live(pipe,pin,tag,codec,*,switch=False,toggle=False,menu=None,pcm_control=False):
    check(codec in ("DTS","DTS_HD"),"codec")
    dest=build.OUT/(tag+".json")
    check(not dest.exists(),"new capture name")
    binary=package()
    before=inspect(pipe,pin,tag+"-pre")
    direct=None
    target=TRIAL
    if before["snapshot"]["enhanced"]:
        check(before["sources"]==[True,True],"OREI source setup")
    else:
        check(codec=="DTS","direct ARC expects DTS")
        direct=controls("bounded-pcm","bounded-dd")
        check_sources(direct,inputs(),False)
        target=sha256(direct.plan.trial).hexdigest()
    check(not toggle or not (direct or switch),"eARC only")
    check(not pcm_control or direct,"stock PCM control only on ARC")
    check(menu is None or (direct and not switch and not toggle and menu in ("auto","speaker")),"direct setting scope")
    mode="--c5-arc-"+menu if menu else "--c5-toggle" if toggle else "--c5-switch" if switch else "--c5-trial"
    cmd,data=command(pipe,pin,mode,binary,driver())
    tv=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    events=queue.Queue()
    rec={"image":sha256(binary).hexdigest(),"codec":codec,"switch":switch,"events":[],"peers":[],"errors":[]}
    rec["target"]=target
    rec["toggle"]=toggle
    rec["menu"]=menu
    rec["direct"]=bool(direct)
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
    primer=None
    def send(s):
        tv.stdin.write(s.encode("ascii")+b"\n")
        tv.stdin.flush()
    try:
        if pcm_control:
            primer=source("PCM",direct)
            k,v=primer.q.get(timeout=5)
            check(k=="ready" and v[0]=="PCM" and v[3]==[4,130,0,2] and v[4]==sha256(direct.plan.stock).hexdigest(),"PCM precondition")
            primer.send(b"K")
            pcm_until=time.monotonic()+24
            next_pcm=time.monotonic()+.5
        tv.stdin.write(data)
        tv.stdin.flush()
        started=time.monotonic()
        next_beat=0
        changing=False
        while time.monotonic()-started<155:
            try:v=events.get(timeout=.13)
            except queue.Empty:v={}
            if v is None:break
            if v:print("C5",str(v)[:218],flush=True)
            if primer is not None:
                if primer.proc.poll() is not None or v.get("request")=="source":
                    rec["control"]=primer.close()
                    primer=None
                    last=rec["control"]["events"][-1]
                    check(last[0]=="done" and last[1][0]==0 and last[1][2:4]==[[4,130,0,2],"closed"],"PCM did not close")
                elif time.monotonic()>=next_pcm and time.monotonic()<pcm_until:
                    try:primer.send(b"K")
                    except BrokenPipeError:pass
                    next_pcm=time.monotonic()+.5
            if v.get("request")=="source":
                changing=False
                check(player is None,"source already active")
                if direct:
                    peers=inputs()
                    check_sources(direct,peers,True)
                    check(peers["digest"]==target,"source EDID")
                else:check(observe()["digest"]==target,"source EDID")
                player=source(codec,direct,toggle)
                kind,ready=player.q.get(timeout=6)
                check(kind=="ready" and ready[0]==codec and ready[4]==target and ready[3]==[6,130,0,14 if codec=="DTS_HD" else 2],"source readback")
                player.send(b"K")
                send(codec)
                next_beat=time.monotonic()+.35
            if v.get("link_change"):
                check(direct and menu and player is not None and not rec["peers"],"unexpected source handover")
                changing=True
            if v.get("request")=="stop" and player is not None:
                info=player.close()
                rec["peers"].append(info)
                player=None
                send("stopped")
            if v.get("stock"):break
            if player and not changing:
                if time.monotonic()>=next_beat:
                    check(player.proc.poll() is None,"source exited")
                    player.send(b"K")
                    send("tick")
                    next_beat=time.monotonic()+.35
                while not player.q.empty():
                    kind,x=player.q.get_nowait()
                    if toggle and kind in ("edid","eld_pending","done","ready","reopen"):continue
                    check(kind=="sample" and x[1] and (x[2]==target or toggle),"lost source clock")
        else:raise ValueError("live deadline")
    except Exception as e:rec["errors"].append(str(e)[:150])
    finally:
        if primer is not None:
            try:rec["control"]=primer.close()
            except Exception as e:rec["errors"].append(str(e)[:110])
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
        if direct:check_sources(direct,inputs(),False)
    verify(rec)
    return rec

def verify(rec):
    check(not rec["errors"] and rec["exit"]==0 and not rec["stderr"],"session exit")
    e=rec["events"]
    check(e[-1]==dict(stock=True,driver_absent=True,result=None,model_guard=True),"restoration")
    peers=rec["peers"]
    passed=[v for v in e if "verified" in v]
    check(len(peers)==len(passed)==(2 if rec.get("menu") else 1) and rec["nhk"][1]>rec["nhk"][0],"stream count")
    if rec.get("menu"):
        target=dict(auto="auto",speaker="tv_speaker")[rec["menu"]]
        left=next(x for x in e if x.get("excursion")==target)
        back=next(x for x in e if x.get("restored_menu")==target)
        check(e.index(passed[0])<e.index(left)<e.index(back)<e.index(passed[1]) and rec["direct"] and
              passed[1]["start"]>passed[0]["callback"] and len({x["owner"] for x in [left,back,*passed]})==1,
              "direct menu sequence")
    if rec.get("switch"):
        off=next(x for x in e if x.get("away_pcm"))
        cb=next(x for x in e if x.get("format"))
        back=next(x for x in e if x.get("resumed"))
        check(e.index(passed[0])<e.index(off)<e.index(cb)<e.index(back) and
              cb["format"]==back["resumed"]==rec["codec"] and cb["callback"]>passed[0]["callback"] and
              cb["owner"]==back["owner"]==passed[0]["owner"] and back["count"]==cb["count"]==2 and
              back["steady_us"]>2_500_000,"input switch incomplete")
    for count,(p,t) in enumerate(zip(peers,passed),1):
        samples=[s for k,s in p["events"] if k=="sample"]
        # The Fedora counter restarts when ALSA reopens after renegotiation.
        # Prove each run independently so the first run cannot mask a stalled second one.
        hd=rec["codec"]=="DTS_HD"
        rate=192000 if hd else 48000
        lanes=8 if hd else 2
        opened=None
        runs=[]
        for label,item in p["events"]:
            if label=="ready":
                check(opened is None and item[0]==rec["codec"] and item[4]==rec.get("target",TRIAL)
                      and item[3]==[6,130,0,14 if hd else 2] and f"channels: {lanes}" in item[2]
                      and f"rate: {rate} ({rate}/1)" in item[2],"wrong ALSA transport")
                opened=[]
            elif label=="sample" and item[2]==rec.get("target",TRIAL):
                check(opened is not None and item[1],"unclocked sample")
                opened.append(item[3])
            elif label=="done":
                check(item[0]==0 and item[2:4]==[[4,130,0,2],"closed"] and opened and len(opened)>=3
                    and opened[-1]>opened[0] and opened==sorted(opened),"source did not advance and close")
                runs.append(opened)
                opened=None
        check(opened is None and len(runs)==(2 if rec.get("toggle") else 1),"source opens")
        if rec.get("toggle"):
            ready=[s for k,s in p["events"] if k=="ready"]
            check(len(ready)==2 and all(x[0]==rec["codec"] and x[4]==TRIAL for x in ready),"source did not reopen")
            back=next(x for x in e if x.get("resumed"))
            cb=next(x for x in e if x.get("return") or x.get("format"))
            stamp=cb.get("return",cb)["callback"]
            check(stamp>t["callback"] and back["resumed"]==rec["codec"] and back["count"]==2 and
                  back["owner"]==t["owner"] and back["steady_us"]>2_500_000,"eARC toggle evidence")
            samples=[s for s in samples if s[2]==TRIAL]
        if rec.get("menu") and count==1 and samples and samples[-1][2]!=rec["target"]:
            # The first changed EDID terminates the peer immediately.
            samples=samples[:-1]
        check(p["exit"]==0 and len(samples)>=(3 if rec.get("direct") else 5) and all(s[1] and s[2]==rec.get("target",TRIAL) for s in samples)
            and p["events"][-1][0]=="done" and p["events"][-1][1][0]==0,"Fedora output")
        check(t["verified"]==rec["codec"] and t["steady_us"]>=(1_600_000 if rec.get("direct") else 2_300_000) and t["count"]==count and
              t["start"]<t["callback"]<=t["since"] and t["hz"]==("48000" if rec["codec"]=="DTS" else "192000"),"C5 callback evidence")
