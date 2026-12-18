"""Local x86-64 Linux companion to validate_event5. Requires only Python 3
and the test builds in build/. Uses unnamed socket pairs and synthetic data.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import struct
import time

ROOT=Path(__file__).resolve().parent
BUILD=ROOT/"build"
DEST=BUILD/"linux-process.json"
IEC=(ROOT.parent/"Stage2-core/silent.iec").read_bytes()[:2048]
ID=bytes.fromhex(json.loads((ROOT.parent/"C5-33.31.69-evidence.json").read_text())["GNU_build_id"])
ROUTE=(2,1,0,0,1)
BASE=(0,0,2,1,0,1)
ACTIVE=(5,1,1,0,1,0)
UID=0x21c0003
SINK=0x3240003
DEC=0x701


def check(ok,error):
    if not ok:
        raise RuntimeError(error)


def now():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1_000_000


def launch(role,sockets):
    # Duplicate only these local sockets. Every other pair endpoint has CLOEXEC.
    name=str(BUILD/("lab-"+role+".elf"))
    handles=[fcntl.fcntl(s.fileno(),fcntl.F_DUPFD_CLOEXEC,10) for s in sockets]
    try:
        actions=[(os.POSIX_SPAWN_DUP2,k,i+3) for i,k in enumerate(handles)]
        return os.posix_spawn(name,[name],{},file_actions=actions)
    finally:
        for k in handles:
            os.close(k)
        for s in sockets:
            s.close()


def proof(request,trigger):
    state=0x7fff
    dsp=BASE
    decoder=0
    if trigger==0:
        state &= ~2048
    else:
        op=struct.unpack_from("<I",request,32)[0]
        decoder=DEC
        if op<9: state &= ~(8192|16384)
        if op<8: state &= ~4096
        if op<7:
            dsp=(*ACTIVE[:4],int(op<6),int(op>=5))
        elif op in (7,8):
            dsp=(0,1,1 if op==7 else 2,1,0,1)
    return request+struct.pack("<Q20s13I",now(),ID,state,decoder,*dsp,*ROUTE)


def sample(no,event):
    # Matches the C5 lab sample ABI. Bound counter values are synthetic.
    active=event in (3,5)
    status=struct.pack("<4I",5,2,48000,2) if event==5 else b""
    v=[event,16383,0,0,37,4096 if active else 512,1,1,1,int(event!=0),
       8,48,4,48000,2,3,1,UID,0x20,0,63 if event>=2 else 0,int(active),
       5 if active else 0,1,int(not active),11 if active else 0,
       8192 if active else 0,4 if active else 0,1000,0,0,DEC if event else 0,1,int(not active)]
    return (struct.pack("<Q4I34I",now(),no,SINK,3,len(status),*v)
            +status.ljust(16,b"\0")+IEC)


def pair():
    return socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)


def scenario(name):
    ctl,owner=pair()
    channel,observer=pair()
    audio,feed=pair()
    service,recovery=pair()
    wait={}
    service.settimeout(3)
    try:
        wait["stop"]=launch("stop",[owner,channel,recovery])
        wait["watch"]=launch("watch",[observer,feed])
        origin=now()
        binding=struct.pack("<Q6I",origin,0x43350002,37,1,UID,SINK,0)
        service.send(proof(binding+struct.pack("<2I",1,0),0))
        def command(op):
            packet=service.recv(128)
            check(len(packet)==40 and packet[:32]==binding and
                  struct.unpack_from("<I",packet,32)[0]==op,(name,op,packet[32:]))
            return packet
        req=command(2)
        service.send(proof(req,0))
        command(3)
        trigger=now()
        if name in ("candidate","early","unanswered"):
            events=(0,1,2,5,3) if name=="early" else (0,1,2,3,5)
            for i,kind in enumerate(events):
                audio.send(sample(i+1,kind))
        elif name=="controller_closed":
            ctl.close()
        elif name=="observer_exited":
            os.kill(wait["watch"],signal.SIGKILL)
        elif name=="observer_stalled":
            os.kill(wait["watch"],signal.SIGSTOP)
        elif name=="truncated":
            audio.send(sample(1,0)[:-1])
        else:
            raise ValueError(name)
        for op in range(4,11):
            request=command(op)
            if op==4:
                latency=now()-trigger
            if name=="unanswered" and op==5:
                break
            service.send(proof(request,1))
        # Reap only our children. Wait is bounded even if the program regresses.
        until=now()+2000
        while now()<until:
            pid,status=os.waitpid(wait["stop"],os.WNOHANG)
            if pid:
                del wait["stop"]
                code=os.waitstatus_to_exitcode(status)
                break
            time.sleep(.002)
        else:
            raise TimeoutError("recovery process did not exit")
        expected=10 if name in ("candidate","early") else 30 if name=="unanswered" else 0
        check(code==expected,(name,code,expected))
        if code==10:
            ctl.settimeout(.3)
            notice=struct.unpack("<Q6IQ10I",ctl.recv(128))
            check(notice[11:15]==(5,2,48000,2) and notice[15]==(4 if name=="early" else 5),
                  "missing post-stop diagnostic")
        if name=="observer_stalled":
            check(1501<=now()-origin<=2400,"watchdog did not bound a stalled process")
        if name=="unanswered":
            check(now()-trigger>=100,"missing acknowledgement timed out too soon")
        return dict(exit=code,ms_to_fence=latency,ms_to_reap=now()-trigger)
    finally:
        for s in (ctl,owner,channel,
                  observer,audio,feed,service,recovery):
            s.close()
        for pid in wait.values():
            if not os.waitpid(pid,os.WNOHANG)[0]:
                os.kill(pid,signal.SIGKILL)
                os.waitpid(pid,0)


if __name__=="__main__":
    DEST.unlink(missing_ok=True)
    result={k:scenario(k) for k in ("candidate","early","truncated","controller_closed",
            "observer_exited","observer_stalled","unanswered")}
    out=dict(scope="Local Linux x86-64 builds, real processes and sockets, synthetic acknowledgements",
             scenarios=result,sha256={k:hashlib.sha256((BUILD/("lab-"+k+".elf")).read_bytes()).hexdigest()
                                      for k in ("watch","stop")})
    DEST.write_text(json.dumps(out,indent=2)+"\n")
    print(json.dumps(result))
