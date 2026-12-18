"""Run in isolated Python from stdin with the C5 PCM and format readers.
The guardian owns output mute. Only its temporary child cues the Onn.
Exiting the child closes the sole peer socket, without a stop command.
"""
import socket

FALLBACK = [2,1,0,0,1]
DROPPED = 73


def stopped(r):
    return r[1]=="NO_AUDIO" and r[4]==0 and r[7]==FALLBACK


def switch_child(base, start, s, fd, active):
    def record(key, val):
        os.write(fd,(json.dumps([key,val],separators=(",",":"))+"\n").encode("ascii"))
    try:
        bit=int(active)
        # Parent closes its socket before authorizing a cue.
        require(CLOCK()-start<600000, "late start")
        began=CLOCK()
        s.sendall(b"G" if active else b"P")
        record("cue_us",began-start)
        i=0
        while CLOCK()-began<920000:
            r=reading(base,start,i%6==0)
            record("row",r)
            require(not signal_loss(r,bit), "switch mute or link")
            if stopped(r) or not active:
                confirm=reading(base,start,True)
                record("row",confirm)
                require(not signal_loss(confirm,bit) and confirm[11]==1 and confirm[15]==bit,
                        "intermediate mute or link")
                if not active:
                    require(confirm[7]==PCM and confirm[1]=="PCM", "preview changed")
                elif not stopped(confirm):
                    i+=1
                    continue
                # Deliberately skip every normal cleanup step in the switching
                # process. No webOS service, driver or other process is killed.
                record("confirmed_us",CLOCK()-start)
                os._exit(DROPPED)
            require(r[7]!=AC3,"missed intermediate state")
            i+=1
            time.sleep(.012)
        raise ValueError("change not observed in time")
    except BaseException as e:
        record("switch_error",str(e))
    finally:
        os._exit(74)


def supervise(base, start, sock, active, log):
    rd,wr=os.pipe()
    gate_r,gate_w=os.pipe()
    pid=os.fork()
    if pid==0:
        try:
            os.close(rd)
            os.close(gate_w)
            if os.read(gate_r,1)==b"1":
                switch_child(base,start,sock,wr,active)
        finally:
            os._exit(75)
    sock.close()
    os.close(wr)
    os.close(gate_r)
    os.write(gate_w,b"1")
    os.close(gate_w)
    buf=b""
    try:
        while True:
            left=1800000-(CLOCK()-start)
            require(left>0 and select.select([rd],[],[],left/1e6)[0],"switch observer timeout")
            chunk=os.read(rd,4096)
            if not chunk:
                log["loss_us"]=CLOCK()-start
                break
            buf+=chunk
            while b"\n" in buf:
                line,buf=buf.split(b"\n",1)
                key,v=json.loads(line)
                if key=="row":
                    log["rows"].append(v)
                else:
                    log[key]=v
    finally:
        os.close(rd)
    log["switch_exit"]=os.waitstatus_to_exitcode(os.waitpid(pid,0)[1])
    log["switch_rows"]=len(log["rows"])
    require(not buf and log["switch_exit"]==DROPPED and "confirmed_us" in log,
            "unexpected switch exit")


def guarded_recovery(base,start,active,log,setter):
    bit=int(active)
    # The source has a local EOF watcher and finite playback. Keep the TV
    # muted beyond its PCM trailer and require stable ownership at release.
    until=4200000 if active else 400000
    n=0
    while CLOCK()-start<until:
        t=CLOCK()
        try:
            r=reading(base,start,n%5==0)
            log["rows"].append(r)
            trouble=signal_loss(r,bit)
            if trouble and trouble not in log["errors"]:
                log["errors"].append(trouble)
        except Exception as e:
            log["errors"].append("guard "+str(e))
            break
        n+=1
        time.sleep(max(.002,(t+25000-CLOCK())/1e6))
    last="PCM absent"
    while CLOCK()-start<9500000:
        try:
            a=snapshot()
            time.sleep(.085)
            b=snapshot()
            current=b["mixer"][5]
            require(all(matches(base,row,current) and row["duration_us"]<120000
                    for row in (a,b)), "mute or endpoint mismatch")
            require(a["graph"]==b["graph"] and a["underflow"]==b["underflow"],
                    "route not settled")
            log["stable"]=[a,b]
            if current!=bit:
                log["errors"].append("mute changed before release")
            break
        except Exception as e:
            last=str(e)
            time.sleep(.12)
    else:
        raise ValueError("cannot confirm PCM "+last)
    # Two additional property-free ownership checks. Only control 81 with
    # selector 32 can be restored, and only on the matching stereo path.
    recover(base,log,start,setter)


def drop_trial(port,token,setter=None):
    for sig in (signal.SIGHUP,signal.SIGINT):
        signal.signal(sig,signal.SIG_IGN)
    active=setter is not None
    log=dict(active=active,baseline_back=False,attempted=[],columns=COLUMNS,
             rows=[],errors=[],after=[],hold=[])
    try:
        require(os.geteuid()==0 and 1024<=port<=65535 and len(token)==32,"trial parameters")
        base=preview()["samples"][-1]
        log["base"]=base
        with socket.create_connection(("192.0.2.227",port),.65,
                                      ("192.0.2.230",0)) as sock:
            sock.sendall(token)
            require(sock.recv(1)==(b"A" if active else b"R"),"peer not ready")
            require(owner_check(base)==(base["graph"],0),"owner changed")
            start=CLOCK()
            try:
                if active:
                    log["attempted"].append(1)
                    setter(1)
                for delay in (.04,.055):
                    time.sleep(delay)
                    row=snapshot()
                    log["hold"].append(row)
                    compare(base,row,int(active))
                require(CLOCK()-start<520000,"slow initial checks")
                supervise(base,start,sock,active,log)
            except BaseException as e:
                log["errors"].append("switch "+str(e))
            finally:
                sock.close()
                guarded_recovery(base,start,active,log,setter)
    except BaseException as e:
        log["errors"].append(type(e).__name__+" "+str(e))
    print(json.dumps(log,separators=(",",":")),flush=True)
