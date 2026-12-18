"""Local process and timer comparison. No Android, TV, audio or network I/O."""
import json
import os
import signal
import struct
import time
from hashlib import sha256
from local_process import BUILD,UID,SINK,DEC,check,launch,pair

DEST=BUILD/"deadline-process.json"
def us():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)//1000

def evaluate(case):
    worker,driver=pair()
    gate,feed=pair()
    stop,alarm=pair()
    role=None
    try:
        for s in (worker,gate,stop): s.settimeout(2)
        role=launch("deadline",[driver,feed,alarm])
        check(worker.recv(8)==struct.pack("<I",1),"ready")
        now=us()
        msg=struct.pack("<Q6I2Q8I",now//1000,0x43350002,37,1,UID,SINK,0,now,0,
                        1,1,7,DEC,0x41b0001,0x32e0002,0x23c0003,63)
        worker.send(msg)
        data=gate.recv(32)
        check(len(data)==24,"gate did not arm")
        issued,end,serial,epoch=struct.unpack("<2Q2I",data)
        check(issued>=now and issued<end==now+20000 and (serial,epoch)==(7,37),"permit")
        # This consumer makes a local decision on each possible burst.
        # A queued permit is unusable after its own deadline or peer loss.
        def allowed(t):
            import select
            return issued<=t<end and not select.select([gate],[],[],0)[0]
        check(allowed(us()),"initial permit expired")
        if case=="completed": worker.send(msg)
        elif case=="replaced": worker.send(msg[:8+4]+struct.pack("<I",38)+msg[16:])
        elif case=="malformed": worker.send(msg[:-1])
        elif case=="lost": worker.close()
        elif case=="guard-paused":
            os.kill(role,signal.SIGSTOP)
            time.sleep(.04)
            check(not allowed(us()),"consumer renewed a paused guard")
            os.kill(role,signal.SIGCONT)
        elif case=="guard-exited":
            os.kill(role,signal.SIGKILL)
        else:
            check(case in ("wait-100","wait-5000"),"unknown scenario")
        data=stop.recv(32)
        received=us()
        check(not allowed(received) and gate.recv(32)==b"","feed still permitted")
        status=os.waitpid(role,0)[1]
        role=None
        code=os.waitstatus_to_exitcode(status)
        if case=="guard-exited":
            check(not data and code==-signal.SIGKILL,"missing guard produced a result")
            return dict(exit=code,source_closed=True,verified_stop=False)
        at,due,num,state=struct.unpack("<2Q2I",data)
        expected=2 if case=="completed" else 4 if case=="replaced" else 3
        check(due==end and num==serial and state==expected and
              code==(0 if expected==2 else 30),"terminal outcome")
        if case.startswith("wait-"):
            # The simulated worker gives no response for the whole wait.
            other_end=now+int(case.split("-")[1])*1000
            check(end<=at<=received<other_end,"timeout could not precede the stalled worker")
            time.sleep(max(0,(other_end-us())/1000000))
            check(not allowed(us()),"expired gate reopened")
        return dict(exit=code,source_closed=True,decision_us=at-now,
                    permit_us=end-now,after_deadline_us=max(0,at-end))
    finally:
        for s in (driver,feed,alarm,worker,gate,stop): s.close()
        if role and not os.waitpid(role,os.WNOHANG)[0]:
            os.kill(role,signal.SIGKILL)
            os.waitpid(role,0)

if __name__=="__main__":
    DEST.unlink(missing_ok=True)
    result={k:evaluate(k) for k in ("completed","replaced","malformed","lost",
            "guard-paused","guard-exited","wait-100","wait-5000")}
    out=dict(scenarios=result,sha256=sha256((BUILD/"lab-deadline.elf").read_bytes()).hexdigest(),
             scope="Local x86-64 Linux process, synthetic source permit and worker, no audio")
    DEST.write_text(json.dumps(out,indent=2)+"\n")
    print(result)
