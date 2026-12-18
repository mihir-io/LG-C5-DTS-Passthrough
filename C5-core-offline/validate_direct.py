"""No physical devices. Test the C5 decision logic and the JVM on loopback."""
from pathlib import Path
import json
import base64
import os
import secrets
import socket
import struct
import subprocess
import threading
import unittest
import time

import direct_observer as d

HERE=Path(__file__).resolve().parent
def local(n=12,slow=0,deny=0,split=False):
    from counter_watch import watch_dialogue
    key=secrets.token_bytes(32)
    epoch=secrets.randbelow(2**62)+1
    p=subprocess.Popen([os.environ.get("C5_JAVA","java"),"-cp",str(HERE/"build/direct"),"DesktopCounter"],
                       stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        p.stdin.write(base64.b64encode(struct.pack(">Qi",epoch,n)+key))
        p.stdin.flush()
        hello=p.stdout.readline()
        if not hello.startswith(b"READY "): raise RuntimeError(p.stderr.read().decode())
        port=int(hello.split()[1])
        parent,child=socket.socketpair()
        reads=[]
        def fake():
            reads.append(time.monotonic_ns())
            return len(reads)!=d.PRE+deny if deny else True
        worker=threading.Thread(target=d.observe_worker,args=(child,fake,slow),daemon=True)
        worker.start()
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as peer:
                peer.connect(("127.0.0.1",port))
                peer.setblocking(False)
                tv=(watch_dialogue if split else d.dialogue)(peer,parent,key,epoch,n)
                # A silent peer deliberately drops subsequent datagrams.
                # Keep its socket open to avoid an ICMP error instead.
                out,err=p.communicate(timeout=2)
        finally:
            try: parent.sendall(d.TICKET.pack(0))
            except OSError: pass
            parent.close()
            worker.join(1)
            if worker.is_alive(): raise RuntimeError("worker alive")
        if p.returncode: raise RuntimeError(err.decode())
        source=json.loads(out)
        return tv,source
    finally:
        if p.poll() is None: p.kill()
        p.wait()
        for handle in (p.stdout,p.stderr,p.stdin): handle.close()

class Deadlines(unittest.TestCase):
    def test_full(self):
        w=d.Window(750)
        for i in range(1,751):
            t=50000+(i-1)*32000//3
            self.assertTrue(w.enter(i,t))
            self.assertTrue(w.finish((i,t+50,t+4500,True),t+4800))
        self.assertEqual(w.sent,750)
        self.assertFalse(w.enter(751,t+10667))

    def test_failures(self):
        for change in ("duplicate","missing","wrong","stale","reversed","expired",
                       "past","early","denied","repeated","prior","future","cancelled"):
            with self.subTest(change=change):
                w=d.Window(10)
                self.assertTrue(w.enter(1,100))
                old=(1,101,505,True)
                if change=="duplicate": ok=w.enter(1,104)
                elif change=="cancelled":
                    w.cut("lost")
                    ok=w.finish(old,600)
                elif change=="repeated":
                    self.assertTrue(w.finish(old,600))
                    ok=w.finish(old,601)
                elif change in ("prior","past","early"):
                    self.assertTrue(w.finish(old,600))
                    if change=="prior":
                        self.assertTrue(w.enter(2,12000))
                        ok=w.finish((2,12001,20098,True),20100)
                    else: ok=w.enter(2,20100 if change=="past" else 599)
                else:
                    r={"missing":None,"wrong":(2,101,505,True),"stale":(1,90,500,True),
                       "reversed":(1,200,100,True),"expired":old,"future":(1,101,1000,True),
                       "denied":(1,101,505,False)}[change]
                    ok=w.finish(r,20100 if change=="expired" else 600)
                self.assertFalse(ok)
                self.assertTrue(w.reason)
                self.assertFalse(w.enter(w.sent+1,20200))
                self.assertFalse(w.finish(old,20210))

    def test_message(self):
        key=bytes(32)
        pkt=d.encode(key,7,d.ASK,3)
        self.assertEqual(d.decode(key,7,pkt),(d.ASK,3))
        for body in (pkt+b"x",pkt[:-1],pkt[:11]+b"z"+pkt[12:],d.encode(key,6,d.ASK,3),
                     d.encode(b"other",7,d.ASK,3)):
            with self.assertRaises(ValueError): d.decode(key,7,body)

    def test_watch(self):
        tv,src=local(split=True)
        self.assertEqual((tv["state"],src["state"],src["accepted"]),("complete","complete",12))
        # Fault the first active read. A Windows scheduling overrun on
        # an earlier healthy read must not mask the requested fault.
        tv,src=local(slow=1,split=True)
        self.assertEqual(tv["state"],"observer_expired")
        self.assertNotEqual(src["state"],"complete")
        tv,src=local(deny=1,split=True)
        self.assertEqual(tv["state"],"status_denied")
        self.assertNotEqual(src["state"],"complete")

    def test_loop(self):
        tv,src=local()
        print("loop",tv["state"],src["state"],src["accepted"])
        self.assertEqual((tv["state"],src["state"],src["accepted"]),("complete","complete",12))

    def test_block(self):
        tv,src=local(slow=2)
        print("stall",tv["state"],src["state"],src["accepted"])
        self.assertEqual((tv["state"],src["accepted"]),("observer_expired",1))
        self.assertNotEqual(src["state"],"complete")

    def test_change(self):
        tv,src=local(deny=2)
        print("drift",tv["state"],src["state"],src["accepted"])
        self.assertEqual((tv["state"],src["accepted"]),("status_denied",1))
        self.assertNotEqual(src["state"],"complete")

if __name__=="__main__":
    unittest.main(verbosity=2)
