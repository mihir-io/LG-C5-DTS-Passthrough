"""C5-side supervisor. Concatenated with the checked PCM/format helpers.
Parent owns the sole Onn connection. A delayed property read in the sampler
cannot extend the Onn's deadline or keep a socket open. All times in us.
"""
EXTENDED_CORE=False
DOLBY_CONTROL=False
def sample_path(base,start,wr,active,expected=1):
    i=0
    kind="AC3" if DOLBY_CONTROL else "DTS"
    codec=1 if DOLBY_CONTROL else 5
    while CLOCK()-start<(17600000 if DOLBY_CONTROL or (active and EXTENDED_CORE) else 3400000):
        t=CLOCK()
        try:
            row=reading(base,start,i%3==0)
            if active and i%3==0:
                check_active(False)
            fault=signal_loss(row,expected)
            if row[1] not in ("NO_AUDIO","PCM",kind) or (
                    row[1]==kind and row[2]!=48000):
                fault="source changed"
            if row[11]==1 and row[1]==kind and row[13] not in (0,codec):
                fault="wrong DSP format"
            if row[1]==kind and row[4] and row[3] not in ("PCM",kind,"UNKNOWN"):
                fault="unexpected decoder"
        except Exception as e:
            row=None
            fault=type(e).__name__+" "+str(e)[:70]
        os.write(wr,(json.dumps([row,fault],separators=(",",":"))+"\n").encode("ascii"))
        if fault:return
        time.sleep(max(.002,(t+24000-CLOCK())/1e6))
        i+=1

def feed(base,sock,r,active,expected=1):
    require(expected==1 or (expected==0 and DOLBY_CONTROL and not active),"mute expectation")
    t0=CLOCK()
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        try:
            sock.close()
            os.close(rd)
            sample_path(base,t0,wr,active,expected)
        finally:os._exit(0)
    os.close(wr)
    buf=b""
    sent=False
    owed=False
    due=t0+135000
    try:
        while CLOCK()<due:
            left=max(0,due-CLOCK())
            ready=select.select([rd,sock],[],[],left/1e6)[0]
            require(ready,"late audio sample or heartbeat")
            if sock in ready:
                msg=sock.recv(1)
                if msg==b"X":
                    r["source_released"]=True
                    break
                require(owed and msg==b"k","unexpected peer response")
                owed=False
            if rd in ready:
                data=os.read(rd,4096)
                require(data,"sampler lost")
                buf+=data
                if b"\n" not in buf:continue
                line,buf=buf.split(b"\n",1)
                row,fault=json.loads(line)
                r["stream"].append(row)
                require(not fault,fault or "sampler")
                now=CLOCK()
                require(not buf and now-t0-row[0]<95000 and now<due,"stale reading")
                if not sent:
                    require(row[1]=="PCM" and row[7]==PCM and row[11]==1 and row[15]==expected,
                            "unexpected PCM or mute")
                    r["cue_us"]=now-t0
                    sock.sendall(b"C" if DOLBY_CONTROL else b"G" if active else b"P")
                    sent=True
                    hard=now+(16800000 if DOLBY_CONTROL or (active and EXTENDED_CORE) else
                              2950000 if active else 1160000)
                    due=min(hard,now+130000)
                elif not owed:
                    sock.sendall(b"K")
                    owed=True
                    r["renewals"]+=1
                    due=min(hard,now+130000)
                if now>=hard:break
        require(r.get("source_released"),"no timely release")
    finally:
        r["cut_us"]=CLOCK()-t0
        try:sock.shutdown(socket.SHUT_WR)
        except OSError:pass
        os.close(rd)
        os.waitpid(pid,os.WNOHANG)

def settled(base,bit,end):
    last="no PCM"
    while CLOCK()<end:
        try:
            a=snapshot()
            time.sleep(.085)
            b=snapshot()
            require(all(matches(base,s,bit) and s["duration_us"]<120000 for s in (a,b)),
                    "mute or endpoint differs")
            require(a["graph"]==b["graph"] and a["underflow"]==b["underflow"] and
                    owner_check(base)==(a["graph"],bit),"unsettled route")
            return [a,b]
        except Exception as e:
            last=str(e)[:110]
            time.sleep(.085)
    raise ValueError("cannot confirm PCM "+last)

def wait_return(base,sock,r,sent,expected=1):
    # Read after half-close to confirm local PCM trailer. Ownership checks
    # below are still mandatory if an acknowledgement is lost.
    if not sent:return
    end=CLOCK()+3350000
    msg=b""
    while CLOCK()<end and b"T" not in msg:
        if select.select([sock],[],[],.015)[0]:
            part=sock.recv(8)
            if not part:break
            msg+=part
            require(len(msg)<=4 and all(c in b"kXT" for c in msg),"trailer protocol")
        if b"T" not in msg:
            x=reading(base,end-3350000,len(r["trailer"])%4==0)
            r["trailer"].append(x)
            reason=signal_loss(x,expected)
            if reason and reason not in r["errors"]:r["errors"].append(reason)
    r["trailer_ack"]=msg.endswith(b"T")
    require(r["trailer_ack"],"missing PCM trailer acknowledgement")

def run_peer(port,key,driver=None,collect=False):
    for sig in (signal.SIGINT,signal.SIGHUP,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    active=driver is not None
    r=dict(active=active,columns=COLUMNS,errors=[],attempted=[],hold=[],stream=[],trailer=[],
           after=[],baseline_back=False,renewals=0)
    def fail(where,e):
        r["errors"].append(where+" "+type(e).__name__+" "+str(e)[:110])
    sock=None
    try:
        require(1024<=port<=65535 and len(key)==32 and not (DOLBY_CONTROL and active),"session")
        if active:base=driver.prepare(r)
        else:
            base=preview()["samples"][-1]
            require(audio_absent(),"stock driver required")
        r["base"]=base
        sock=socket.create_connection(("192.0.2.227",port),.6,("192.0.2.230",0))
        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        sock.settimeout(.35)
        sock.sendall(key)
        require(sock.recv(1)==(b"A" if DOLBY_CONTROL else b"D" if active else b"S"),"source not ready")
        require(owner_check(base)==(base["graph"],0) and audio_absent(),"route changed")
        began=CLOCK()
        r["attempted"].append(1)
        mixer_request(1)
        for d in (.045,.06):
            time.sleep(d)
            row=snapshot()
            r["hold"].append(row)
            compare(base,row,1)
        require(CLOCK()-began<560000,"slow initial mute")
        if active:driver.enter(base,r)
        require(CLOCK()-began<3600000 and owner_check(base)==(base["graph"],1),"not ready")
        feed(base,sock,r,active)
    except BaseException as e:fail("trial",e)
    finally:
        if sock is not None:
            try:
                try:sock.shutdown(socket.SHUT_WR)
                except OSError:pass
                wait_return(base,sock,r,"cue_us" in r)
            except BaseException as e:fail("return",e)
            finally:close_source(sock)
        if active:
            try:driver.finish(r)
            except BaseException as e:fail("driver",e)
        if r["attempted"]:
            try:
                require(audio_absent() and (not active or driver.safe),"removal unconfirmed")
                # No blind inverse operation. Require matching stable PCM twice
                # and again immediately before returning the original bit.
                r["stable"]=settled(base,1,CLOCK()+3200000)
                require(audio_absent() and owner_check(base)==(r["stable"][-1]["graph"],1),
                        "changed on return")
                def release(bit):
                    require(bit==0 and audio_absent() and owner_check(base)==
                            (r["stable"][-1]["graph"],1),"changed at release")
                    mixer_request(0)
                recover(base,r,CLOCK(),release)
                r["total_us"]=CLOCK()-began
            except BaseException as e:fail("restore",e)
    if collect:return r
    print(json.dumps(r,separators=(",",":")),flush=True)
