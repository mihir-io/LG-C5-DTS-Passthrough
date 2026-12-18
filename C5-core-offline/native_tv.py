"""Laptop-only transport for the native ARM worker. No Python is sent to webOS."""
from native_build import build
from pathlib import Path
from hashlib import sha256
import json,subprocess,sys,time
from pcm_interrupt import ssh

def package(verified=True):
    data=build.binary()
    if verified:
        replay=json.loads((build.OUT/"replay.json").read_text())
        faults=json.loads((build.OUT/"faults.json").read_text())
        if not (sha256(data).hexdigest()==replay["binary"]==faults["binary"]
                and len(replay["tests"])>=19 and all(x["ok"] for x in replay["tests"].values())
                and len(faults["rejections"])>=34):raise ValueError("replay or negative checks incomplete")
    return data

def command(pipe,pin,mode,image,extras=None,recording=b""):
    import io,tarfile
    interactive=("--c5-trial","--c5-switch","--c5-resident","--c5-toggle","--c5-arc-auto","--c5-arc-speaker")
    if mode not in ("--c5-inspect","--c5-sync","--replay","--c5-rehearse","--c5-audit","--c5-guard-test","--c5-pcm","--c5-recovery-check",*interactive):
        raise ValueError("unknown session")
    if mode not in ("--replay","--c5-inspect","--c5-guard-test"):
        device=json.loads((build.OUT/"device.json").read_text())
        history=json.loads((build.OUT/"replay.json").read_text())
        if device["binary"]!=sha256(image).hexdigest() or device["decisions"]!=history["decisions"]:
            raise ValueError("on-device verification required")
    items={"c5-supervisor":image}
    if extras:
        if mode not in ("--c5-audit","--c5-rehearse","--c5-pcm",*interactive) or set(extras)!={"earc_route-5.4.ko"}:
            raise ValueError("unexpected assets")
        items.update(extras)
    if mode=="--replay":
        if not recording:raise ValueError("empty replay")
        items["replay.txt"]=recording
    launch=ssh(pipe,pin)
    cmd="""set -eu
umask 077
[ "$(readlink -f /tmp)" = /tmp ]
grep -q ' /tmp tmpfs ' /proc/mounts
z=$(mktemp -d /tmp/c5-rust.XXXXXX)
cd "$z"
trap 'cd /; rm -f "$z/c5-supervisor" "$z/earc_route-5.4.ko" "$z/replay.txt"; rmdir "$z"' EXIT
trap '' HUP
tar -xzf -
"""
    payload=io.BytesIO()
    with tarfile.open(fileobj=payload,mode="w:gz",format=tarfile.USTAR_FORMAT) as archive:
        for fname,content in items.items():
            f=tarfile.TarInfo(fname)
            f.size=len(content)
            f.mode=0o600
            archive.addfile(f,io.BytesIO(content))
            cmd+=f'test "$(sha256sum {fname} | cut -d " " -f 1)" = {sha256(content).hexdigest()}\n'
    if mode in interactive:
        # The ARCHIVE and subsequent control lines use one SSH stream. Limit
        # extraction precisely, even on BusyBox builds with buffered head.
        cmd=cmd.replace("tar -xzf -",f"dd bs=1 count={len(payload.getvalue())} 2>/dev/null | tar -xzf -")
    cmd+="chmod 700 c5-supervisor\n"
    cmd+=f"./c5-supervisor {mode}"+(" < replay.txt" if mode=="--replay" else "")+"\n"
    launch[-1]=cmd
    return launch,payload.getvalue()

def run(pipe,pin,mode,extra=b"",timeout=42):
    extras=driver() if mode in ("--c5-audit","--c5-rehearse","--c5-pcm") else None
    cmd,data=command(pipe,pin,mode,package(),extras,recording=extra)
    cp=subprocess.run(cmd,input=data,capture_output=True,timeout=timeout)
    if cp.returncode:raise RuntimeError((mode,cp.returncode,cp.stderr.decode("ascii","replace")[-250:],cp.stdout[-210:]))
    return cp.stdout

def driver():
    b=(build.HERE/"inputs"/"earc-test"/"earc-audio.elf-data").read_bytes()
    if sha256(b).hexdigest()!="63b4cca45ce12e704c24d754469bd2841dcc4cbec59432fe7d11c8e61677df55":
        raise ValueError("wrong external module")
    return {"earc_route-5.4.ko":b}

def replay(pipe,pin):
    from rust_replay import inputs,recordings,verify
    expected=json.loads((build.OUT/"replay.json").read_text())
    cases=recordings()
    raw=inputs(cases)
    if sha256(raw).hexdigest()!=expected["inputs"]:raise ValueError("recordings changed")
    out=run(pipe,pin,"--replay",raw)
    if sha256(out).hexdigest()!=expected["decisions"] or verify(cases,out)!=expected["tests"]:
        raise ValueError("C5 replay differs from native build")
    report=dict(binary=expected["binary"],decisions=expected["decisions"],calls=len(out.splitlines()))
    (build.OUT/"device.json").write_text(json.dumps(report,indent=2))
    print("Native on-device replay",report["calls"],"decisions matched")

def inspect(pipe,pin,tag):
    from arc_live import resume_nhk
    from advert_fedora import observe
    from fedora_probe import get,LINK,STOCK,safe_input
    r=json.loads(run(pipe,pin,"--c5-inspect"))
    s=r["snapshot"]
    now=get("rust-earc-pre02")
    if s["enhanced"]:
        r["changes"]=[k for k in ("services","menu","cache","ports","db","controls","front")
            if not {"front":s["front"]=="1","services":s["services"]==now["services"],
                    "menu":s["menu"][:3]==[now["menu"][k] for k in ("soundOutput","soundOutputDigital","eArcSupport")],
                    "cache":s["cache"]==now["cache"][0],"ports":s["ports"]==now["profile"]["ports"],
                    "db":s["db"]==[now["profile"]["db"][k] for k in ("configd_db.json","configd_factory_db.json")],
                    "controls":all(s["controls"][k]==sorted(now["edid"][k],key=lambda row:-row["inputPort"]) for k in ("data","deviceInfo"))}[k]]
        r["sources"]=[safe_input()==LINK,observe()["digest"]==STOCK]
    r["nhk"]=resume_nhk()
    print(tag,"stock error",r["stock_error"],"changes",r.get("changes"),"sources",r.get("sources"),"NHK",r["nhk"][1]>r["nhk"][0],s["menu"],s["display"],r["frame"]["hdmi"][:4],flush=True)
    with (build.OUT/(tag+".json")).open("x") as f:json.dump(r,f,indent=2)
    if r["stock_error"] or r.get("changes") or not all(r.get("sources",[])) or r["nhk"][1]<=r["nhk"][0]:
        raise ValueError("unverified baseline")
    return r
