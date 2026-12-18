"""One short exchange of counters between the C5 and the Onn.
No audio or control API. The only payload is a fixed-size timing message.
The controller and worker exchange sequence numbers over a local socketpair.
"""
import hashlib
import hmac
import os
import select
import socket
import struct
import time
import json

MAGIC=b"C5P3"
HELLO,WARM,ECHO,ASK,OBSERVED,DENY,STOP,DONE=range(1,9)
PRE,LIMIT,SESSION=8,20000,8000000
PACK=struct.Struct(">4sQii")
TICKET=struct.Struct(">i")
SAMPLE=struct.Struct(">iQQ?")

def stamp():
    if hasattr(time,"CLOCK_BOOTTIME"):
        return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000
    return time.monotonic_ns()//1000  # PC simulation only

def encode(key,epoch,kind,seq):
    packet=PACK.pack(MAGIC,epoch,kind,seq)
    return packet+hmac.new(key,packet,hashlib.sha256).digest()

def decode(key,epoch,packet):
    if len(packet)!=PACK.size+32:
        raise ValueError("size")
    magic,owner,kind,seq=PACK.unpack_from(packet)
    if magic!=MAGIC or owner!=epoch or not hmac.compare_digest(packet,encode(key,epoch,kind,seq)):
        raise ValueError("identity")
    return kind,seq

def wait_msg(sock,due,maxlen=53):
    left=due-stamp()
    if left<=0 or not select.select([sock],[],[],left/1e6)[0]:
        return None
    reply=sock.recv(maxlen)
    if stamp()>=due: return None
    return reply

def observe_worker(channel,read,slow_at):
    # A permit cannot be sent from this worker. An artificial delay, if
    # requested, happens after all read-only diagnostic handles are closed.
    try:
        channel.settimeout(2)
        while True:
            packet=channel.recv(5)
            if not packet: break
            seq,=TICKET.unpack(packet)
            if seq==0: break
            t=stamp()
            try:
                ok=read() is True
                if seq==slow_at: time.sleep(.065)
            except Exception:
                ok=False
            channel.sendall(SAMPLE.pack(seq,t,stamp(),ok))
            if not ok: break
    except (OSError,ValueError,struct.error):
        pass
    finally:
        channel.close()

class Window:
    """One local request in progress, permanently closed on any failure."""
    def __init__(self,n,rolling=False):
        if not 0<n<=(1500 if rolling else 750): raise ValueError("count")
        self.total=n
        self.begin=self.prior=self.due=self.completed=self.opened=self.sent=0
        self.reason=None

    def cut(self,why):
        if self.reason is None: self.reason=why
        return False

    def enter(self,seq,t):
        if self.reason or self.opened or t<=0 or not self.sent<self.total or seq!=self.sent+1:
            return self.cut("sequence")
        if not self.sent:
            self.begin=t
            self.due=t+LIMIT
        if t<self.completed or t>=self.due:
            return self.cut("request_expired")
        self.opened=seq
        self.prior=t
        self.due=min(t+LIMIT,self.due,self.begin+SESSION)
        return True

    def finish(self,sample,now):
        if self.reason or not self.opened or not sample: return self.cut("observer_expired")
        num,start,end,ok=sample
        if num!=self.opened or not ok: return self.cut("status_denied")
        if not self.prior<=start<=end<=now<self.due: return self.cut("stale_observation")
        self.completed=now
        self.sent+=1
        self.opened=0
        self.due=min(self.prior+LIMIT,self.begin+SESSION)
        return True

def observe(pipe,seq,due):
    pipe.sendall(TICKET.pack(seq))
    data=wait_msg(pipe,due,SAMPLE.size)
    return SAMPLE.unpack(data) if data and len(data)==SAMPLE.size else None

def dialogue(remote,channel,key,epoch,n):
    w=Window(2*n,rolling=True)
    log=[]
    begin=stamp()
    def send(tag,sn):
        packet=encode(key,epoch,tag,sn)
        if remote.send(packet)!=len(packet): raise IOError("short counter")
    def receive(due):
        msg=wait_msg(remote,due)
        return decode(key,epoch,msg) if msg else (None,None)
    def end():
        return dict(state=w.reason,observations=w.sent,rows=log,
                    elapsed_us=stamp()-begin,active_us=stamp()-w.begin if w.begin else 0)
    try:
        send(HELLO,n)
        for i in range(1,PRE+1):
            tag,index=receive(stamp()+400000)
            if (tag,index)!=(WARM,i):
                w.cut("warmup");return end()
            r=observe(channel,-i,stamp()+100000)
            if not r or r[0]!=-i or not r[3]:
                w.cut("baseline");return end()
            send(ECHO,i)
        while w.sent<=w.total:
            due=w.due if w.sent else stamp()+300000
            tag,i=receive(due)
            t=stamp()
            if tag is None:
                w.cut("peer_expired");break
            if tag==DONE:
                w.cut("complete" if i==w.sent and n<=i<=2*n else "bad_completion")
                break
            if tag==STOP:
                w.cut("source_stopped");break
            if tag!=ASK or not w.enter(i,t):
                w.cut("invalid_request");break
            r=observe(channel,i,w.due)
            packet=encode(key,epoch,OBSERVED,i)
            check_at=stamp()
            log.append([t-w.begin,r[2]-r[1] if r else -1,check_at-w.begin])
            prior_deadline=w.due
            if not w.finish(r,check_at):
                send(DENY,i);break
            if stamp()>=prior_deadline:
                w.cut("send_expired");break
            if remote.send(packet)!=len(packet):
                w.cut("send_failed");break
        if w.reason is None: w.cut("no_completion")
    except (OSError,ValueError,struct.error) as exc:
        w.cut("transport_"+type(exc).__name__)
    return end()

def tv_counter(port,key,epoch,n,slow_at=0,split=False):
    import signal
    if not (1024<=port<=65535 and len(key)==32 and 0<epoch<2**63 and
            1<=n<=750 and slow_at in (0,5)):
        raise ValueError("setup")
    before=preview()["samples"][-1]
    pcm=CounterPCM(before)
    parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
    pid=os.fork()
    if pid==0:
        parent.close()
        try:
            signal.alarm(14)
            observe_worker(child,pcm.read,slow_at)
        finally:
            os._exit(0)
    child.close()
    try:
        with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as direct:
            direct.bind(("192.0.2.230",0))
            direct.connect(("192.0.2.227",port))
            direct.setblocking(False)
            parent.setblocking(False)
            measure=watch_dialogue if split else dialogue
            result=measure(direct,parent,key,epoch,n)
    finally:
        try: parent.send(TICKET.pack(0))
        except OSError: pass
        parent.close()
        # The session is terminal and the peer socket is gone before cleanup.
        _,status=os.waitpid(pid,0)
    if status: raise ValueError("observer exit")
    result.update(before=before,after=final_pcm(before),worker_reaped=True)
    print(json.dumps(result,separators=(",",":")),flush=True)
