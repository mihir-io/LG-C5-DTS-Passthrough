"""Stock Dolby Digital comparison only. No C5 mixer writes.
Observe the normal, unmuted eARC output through AC-3 playback and PCM return."""
def run_peer(port,key,driver,collect):
    require(driver is None and collect and DOLBY_CONTROL and not EXTENDED_CORE,"stock only")
    require(1024<=port<=65535 and len(key)==32 and audio_absent(),"session")
    r=dict(active=False,expected=0,columns=COLUMNS,errors=[],attempted=[],hold=[],stream=[],
           trailer=[],after=[],baseline_back=False,renewals=0)
    sock=None
    try:
        base=r["base"]=preview()["samples"][-1]
        sock=socket.create_connection(("192.0.2.227",port),.6,("192.0.2.230",0))
        sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        sock.settimeout(.35)
        sock.sendall(key)
        require(sock.recv(1)==b"A","stock AC3 peer required")
        require(audio_absent() and owner_check(base)==(base["graph"],0),"route changed")
        for delay in (.045,.06):
            time.sleep(delay)
            row=snapshot()
            compare(base,row,0)
            r["hold"].append(row)
        feed(base,sock,r,False,0)
    except BaseException as e:r["errors"].append("source "+str(e)[:100])
    finally:
        if sock is not None:
            try:
                try:sock.shutdown(socket.SHUT_WR)
                except OSError:pass
                wait_return(base,sock,r,"cue_us" in r,0)
            except BaseException as e:r["errors"].append("trailer "+str(e)[:100])
            finally:close_source(sock)
        try:
            r["stable"]=settled(base,0,CLOCK()+3200000)
            r["after"]=preview()["samples"]
            require(audio_absent() and all(matches(base,x,0) and x["graph"]==r["stable"][-1]["graph"]
                    for x in r["after"]),"PCM changed")
            r["baseline_back"]=True
        except BaseException as e:r["errors"].append("post "+str(e)[:100])
    return r
