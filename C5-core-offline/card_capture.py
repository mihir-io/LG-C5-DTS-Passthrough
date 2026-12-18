"""On the TV this code checks the current graph and compares native ALSA
reads with amixer. The host supplies a hash-verified read-only ARM64 reader.
Use only on this C5, from stdin. All results return to the PC.
"""

def card_capture(binary,digest):
    import tempfile
    import signal
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    before=preview()["samples"][-1]
    require(hashlib.sha256(binary).hexdigest()==digest and len(binary)<2*1024*1024,"reader digest")
    mounts=[s.split()[2:4] for s in lines("/proc/mounts") if s.split()[1]=="/tmp"]
    require(len(mounts)==1 and mounts[0][0]=="tmpfs" and os.path.realpath("/tmp")=="/tmp"
            and "noexec" not in mounts[0][1].split(","),"temporary storage unavailable")
    def values():
        groups={}
        for num in (20,21,22,81,91,92):
            vals=subprocess.check_output([MIXER,"-c","0","cget","numid="+str(num)],
                stdin=subprocess.DEVNULL,timeout=.3).decode("ascii").splitlines()[-1].strip()
            require(re.fullmatch(r": values=\d+(,\d+)*",vals),"unexpected control")
            groups[str(num)]=list(map(int,vals.split("=")[1].split(",")))
        return groups
    ref=values()
    args=[before[name].rsplit("_",1)[-1] for name in ("source","gain","controller")]
    require(all(re.fullmatch("[0-9a-f]{8}",x) for x in args),"instance")
    result=dict(digest=digest,before=before,stock=ref,build=BUILD)
    fd,path=tempfile.mkstemp(prefix="c5-audio-read-",dir="/tmp")
    try:
        with os.fdopen(fd,"wb") as out:
            out.write(binary)
        with open(path,"rb") as src:
            require(hashlib.sha256(src.read()).hexdigest()==digest,"transfer")
        os.chmod(path,0o500)
        cmd=subprocess.run([path]+args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,timeout=4)
        result["exit"]=cmd.returncode
        result["output"]=cmd.stdout.decode("ascii","replace")[:1300]
        result["err"]=cmd.stderr.decode("ascii","replace")[:240]
    except Exception as e:
        result["error"]=str(e)
    finally:
        os.unlink(path)
        result["removed"]=not os.path.lexists(path)
    try:
        after=snapshot()
        result["after"]=after
        result["stable"]=(identity(before)==identity(after) and observed(after)==observed(before)
                          and after["underflow"]==before["underflow"] and ref==values())
        if result.get("exit")==0:
            v=result["native"]=json.loads(result.pop("output"))
            result["agrees"]=all(v[k]==ref[k] for k in ref) and v["input"]==[0,0,1,0,1,0] and (
                v["controller"]==after["controller_mute"] and v["gain"]==[0,0])
    except Exception as e:
        result["post_error"]=str(e)
    print(json.dumps(result))
