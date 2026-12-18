"""Standalone in-memory observer clock. No external network traffic.
Same guard, worker and PCM evidence used by the direct timing test.
"""
def local_window():
    import signal
    before=preview()["samples"][-1]
    pcm=CounterPCM(before)
    parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
    pid=os.fork()
    if pid==0:
        parent.close()
        try:
            signal.alarm(13)
            observe_worker(child,pcm.read,0)
        finally:
            os._exit(0)
    child.close()
    w=Window(750)
    rows=[]
    try:
        parent.setblocking(False)
        for i in range(1,PRE+1):
            r=observe(parent,-i,stamp()+100000)
            if not r or not r[3]: raise ValueError("baseline")
            time.sleep(.008)
        origin=stamp()
        for i in range(1,751):
            slot=origin+(i-1)*32000//3
            left=slot-stamp()
            if left>0: time.sleep(left/1e6)
            t=stamp()
            if not w.enter(i,t): break
            due=w.due
            r=observe(parent,i,due)
            done=stamp()
            rows.append([t-origin,due-origin,r[2]-r[1] if r else -1,done-origin])
            if not w.finish(r,done): break
        if w.reason is None: w.cut("complete")
    finally:
        try: parent.send(TICKET.pack(0))
        except OSError: pass
        parent.close()
        _,status=os.waitpid(pid,0)
    if status: raise ValueError("worker")
    print(json.dumps(dict(state=w.reason,count=w.sent,rows=rows,before=before,
                          after=final_pcm(before),worker_reaped=True),separators=(",",":")),flush=True)
