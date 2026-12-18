"""C5 PCM supervisor for a one-shot, self-unloading diagnostic. Concatenate
after pcm_observe, pcm_window and card_stock. There is no playback mode.
The live rehearsal gets only our O_RDONLY card reader, no external package.
"""
import signal
import tempfile

CARD_SHA="6fe049d0a2593858e7dd42f3331da4c5f251247f7a74636d9516adcb4ad3ef96"
CLI_SHA="709777ec9a690b58cea9b0273101503dc94aa3498ba94c8eb72f0bbf37355df9"
AUDIO_SHA="63b4cca45ce12e704c24d754469bd2841dcc4cbec59432fe7d11c8e61677df55"
STOCK_SHA="336a705f06d443f77ff7b4a2d469b346c806592c9d8ad3a6d5e961e0c81cbe50"
CLEAN_ENV={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin","LANG":"C","LC_ALL":"C","HOME":"/tmp"}

def file_bytes(root,leaf,buf,pin,executable=False):
    require(hashlib.sha256(buf).hexdigest()==pin,"unrecognized artifact")
    path=os.path.join(root,leaf)
    with open(path,"xb") as out:
        out.write(buf)
    os.chmod(path,0o500 if executable else 0o400)
    with open(path,"rb") as src:
        require(hashlib.sha256(src.read()).hexdigest()==pin,"bad transfer")
    return path

def voice_path(reader,base):
    ids=[base[k].rsplit("_",1)[-1] for k in ("source","gain","controller")]
    require(all(re.fullmatch("[a-f0-9]{8}",i) for i in ids),"instance")
    r=subprocess.run([reader]+ids,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE,env=CLEAN_ENV,timeout=4)
    require(r.returncode==0 and not r.stderr,"native audio read failed")
    data=json.loads(r.stdout)
    require(data["20"][-2:]==[1,1] and data["21"][-2:]==[1,1] and data["22"][-2:]==[1,0]
            and data["81"]==base["mixer"] and data["91"]==[1] and data["92"]==PCM
            and data["controller"]==0 and data["gain"]==[0,0] and data["input"]==[0,0,1,0,1,0]
            and data["code"]==0 and data["cause"]==1 and len(data["usec"])==12,
            "wrong native audio state")
    return data

def audit_log():
    # Do not clear the log or include other kernel messages in any report.
    rawlog=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,env=CLEAN_ENV,
                                  stderr=subprocess.PIPE,timeout=1)
    return [s.split("earc_route: ",1)[1].strip()
            for s in rawlog.decode("ascii","replace").splitlines() if "earc_route: " in s]

def diagnostic_result(old,new):
    # A stale report, log wrap or multiple attempts cannot satisfy the test.
    require(new[:len(old)]==old and len(new)>len(old),"no fresh audit evidence")
    rows=new[len(old):]
    def one(pattern):
        hits=[m.groups() for s in rows for m in [re.fullmatch(pattern,s)] if m]
        require(len(hits)==1,"missing or ambiguous audit field "+pattern.split()[0])
        return [int(x) for x in hits[0]]
    require(rows[-1]=="audit complete; unloading" and rows.count(rows[-1])==1,"incomplete audit")
    require(not any(re.search("refus|not available|unreadable|incomplete|out of range|outside|active|failed",
                              s,re.I) for s in rows),"driver refused or incomplete")
    one(r"decoded LG layout; .+")
    one(r"hdmi gate stock\(returns 0\) addr=.+")
    one(r"hdmi set_output=.+")
    one(r"hdmi adec table=.+ stride=96 codec=\+20 open=\+8 started=\+10")
    one(r"hdmi cb_output_status=.+ shape=1 .+ bound=4 hd-supported=.+")
    one(r"hdmi cb name-load=.+ entries=6")
    one(r"hdmi break walk complete .+")
    adec=one(r"hdmi adec1 codec@\w+=(\d+) open@\w+=(\d+) started@\w+=(\d+)")
    initial=one(r"initial eARC nonpcm=(\d+) rate=(\d+) channels=(\d+) acmod=\d+ mode=\d+ CS0=\w+ CS2=\w+")
    clock=one(r"clock3 ready=1 enabled=1 arc-callback=[01] result=0 rate=(\d+) channels=\d+ flag=[01]")
    output=one(r"output3 type=(\d+) codec=(\d+) channels=(\d+) rate=(\d+) acmod=\d+ flag=\d+ on=(\d+) edge=1 .+")
    require(adec==[1,1,1] and initial==[0,48000,2] and output==[3,0,2,48000,1] and clock==[48000],
            "unexpected PCM diagnostics")
    return dict(adec1=adec,initial=initial,output3=output,clock_hz=clock[0],connected=True,
                lines=len(rows),self_exit_reported=True)

def stock_ok(ev):
    require(ev["audio_extensions_absent"] and ev["signature_enforced"] in ("N","unreported")
            and len(ev["stock"])==8 and len(ev["driver_labels"])==14
            and set(ev["driver_labels"].values())=={1},"unexpected driver configuration")
    require(any(m["sha256"]==STOCK_SHA for m in ev["stock"]),"stock reference mismatch")
    for m in ev["stock"]:
        require(m["size"]==896 and m["entries"]=={"init_module":336,"cleanup_module":824} and
                m["vermagic"]=="5.4.268 SMP preempt mod_unload aarch64","stock module mismatch")
    mounts=[s.split()[2:4] for s in lines("/proc/mounts") if s.split()[1]=="/tmp"]
    require(len(mounts)==1 and mounts[0][0]=="tmpfs" and os.path.realpath("/tmp")=="/tmp"
            and "noexec" not in mounts[0][1].split(","),"tmpfs unavailable")

def audit_once(root,package,base):
    # Only the fixed publisher diagnostic. No user-supplied command line.
    cli,driver=package
    entry=file_bytes(root,"earc-route-load.sh",cli,CLI_SHA)
    obj=file_bytes(root,"earc_route-5.4.ko",driver,AUDIO_SHA)
    layout=module_record(obj)
    require(layout["size"]==896 and layout["entries"]=={"init_module":336,"cleanup_module":824}
            and layout["vermagic"]=="5.4.268 SMP preempt mod_unload aarch64","wrong diagnostic")
    def invoke(args):
        p=subprocess.run(["/bin/sh",entry]+args,env=CLEAN_ENV,cwd=root,
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8)
        require(p.returncode==0 and not p.stderr,"diagnostic refused or interrupted")
        out=p.stdout.decode("ascii","replace")
        require("other-tool:" not in out and "PASSTHROUGH" not in out,"conflicting audio option")
        return out
    require("CHECK OK:" in invoke(["--check"]),"package declined")
    compare(base,snapshot(),0)
    require(audio_absent(),"another audio owner")
    old=audit_log()
    done=invoke([])
    require("AUDIT OK: decoded and unloaded" in done and audio_absent(),"unload unconfirmed")
    return diagnostic_result(old,audit_log())

def supervised_card(reader,package=None):
    for sig in (signal.SIGINT,signal.SIGHUP):
        signal.signal(sig,signal.SIG_IGN)
    r=dict(audit_requested=package is not None,audit_attempted=False,errors=[],after=[],
           baseline_back=False,removed=False,ready_for_dts=False)
    ev=stock()
    stock_ok(ev)
    base=r["baseline"]=ev["after"]
    r["build"]=ev["build"]
    r["taint_before"]=int(raw("/proc/sys/kernel/tainted"))
    start=CLOCK()
    folder=tempfile.TemporaryDirectory(prefix="c5-audio-check-",dir="/tmp")
    root=folder.name
    try:
        exe=file_bytes(root,"card-read",reader,CARD_SHA,True)
        r["native_before"]=voice_path(exe,base)
        compare(base,snapshot(),0)
        previous=audit_log()
        require(audio_absent(),"driver already present")
        require(check_owner(base)["bit"]==0,"changed mute")
        if package is not None:
            r["audit_attempted"]=True
            r["audit"]=audit_once(root,package,base)
        else:
            require(previous==audit_log(),"concurrent audit")
    except Exception as exc:
        r["errors"].append(type(exc).__name__+" "+str(exc)[:120])
    finally:
        # This runs on the TV even if the SSH client disappears. No force
        # unload, audio stop, or unmute may follow a lost ownership check.
        try:
            require(audio_absent(),"unexpected residual module")
            r["native_after"]=voice_path(exe,base)
            def values(row):
                return {k:v for k,v in row.items() if k!="usec"}
            require(values(r["native_after"])==values(r["native_before"]),"mixer drift")
        except Exception as exc:
            r["errors"].append("native postcheck "+type(exc).__name__)
        folder.cleanup()
        r["removed"]=not os.path.lexists(root)
        try:
            require(r["removed"] and audio_absent(),"cleanup unconfirmed")
            for delay in (.06,.11,.22):
                time.sleep(delay)
                require(check_owner(base)["bit"]==0 and audio_absent(),"driver or owner change")
                row=revoke_and_check(None,base,snapshot,audio_absent,compare)
                r["after"].append(row)
            r["taint_after"]=int(raw("/proc/sys/kernel/tainted"))
            r["baseline_back"]=True
        except Exception as exc:
            r["errors"].append("stock postcheck "+type(exc).__name__+" "+str(exc)[:100])
    r["elapsed_us"]=CLOCK()-start
    return r
