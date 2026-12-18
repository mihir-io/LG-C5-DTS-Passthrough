"""Offline independent deadline and recovery validation for firmware 33.31.69."""
from hashlib import sha256
from struct import pack
import json
import sys
import unittest

from audio_port import CMD,HAL_HOLD,PREPARED,WATCH,PULSE,REAPPLY,uid
from audio_readback import load_signal,describe
from build_device import build
from c5_link import compile_link,STATE,LEASE
from device_lab import DROP,FENCE,HALT,RESTORE,RELEASE,DEC_STOP,VERIFY,STATUS,STOPPED_VALUES
from driver_transport import QUEUE,WAIT_SHORT
from firmware import HERE,load
from lg_audio import INPUT,SINK,DEC,HAL
from output import OutputPolicy
from policy import PROGRESS,CLOSED
from recovery import Identity,Guard
from timeout_lab import (TimedDriver,TimedPort,Deadline,build_timer,SPARE,SECOND,
                         PIN,POLL,FINISH,LOST_WORKER,WAITING,TRIPPED,LOCKED,IDLE_HELD,ALL)
import validate as base

DEST=HERE/"build/timeout-validation.json"
RESULT={}


class TimeoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image,module=load()
        RESULT["programs"]=build()
        cls.binaries={k:(base.BUILD/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
        elf,RESULT["adapter"]=compile_link(timeout_lab=True)
        timer,RESULT["deadline"]=build_timer()
        cls.timer=Deadline(timer)
        cls.driver=TimedDriver(image,module,elf,timer)
        cls.policy=OutputPolicy(base.compile_policy(output_status=True))
        cls.route=describe(load_signal())
        RESULT["target"]={k:cls.driver.target[k] for k in ("model","firmware","build_id",
                            "kernel_sha256","stock_module_sha256")}
        RESULT["sessions"]={"ordinary":0,"local_stop":0,"unresolved":0}

    def make(self,index=1):
        m=self.driver
        m.reset(index=index,connected=False)
        self.policy.reset()
        owner=Identity(37,index,m.r(INPUT+0x44),m.decoder_reply,uid(self.route["sink"]))
        guard=Guard(m,self.policy,base.CORE,owner=owner,fallback=base.FALLBACK)
        p=TimedPort(guard,self.binaries,self.route)
        p.standby_us=100
        return p.prepare().feed(50,PROGRESS).feed(70,STATUS)

    def fault(self,p,op=DROP,n=1,short=False,delay=0,permanent=False,key=None):
        m=p.m
        pair=key or (p.ident[2],"mute-output")
        m.w(WAIT_SHORT,int(short),1)
        matches=[]
        def inject(sender,observed):
            if observed!=op: return
            matches.append(observed)
            if len(matches)==n:
                if delay: m.defer_ticks[pair]=delay
                else: m.no_reply.add(pair)
        p.between=inject
        if not permanent:
            def clear(sender):
                # Only the parked request is lost. The outstanding
                # ticket in LG's queue remains present and unanswered.
                m.no_reply.clear()
                m.defer_ticks.clear()
            p.on_trip=clear

    def expect(self,p,case):
        m=p.m
        code=p.run()
        RESULT["sessions"][case]+=1
        self.assertEqual(code,10 if case=="ordinary" else 30,(p.reasons,p.actions))
        self.assertFalse(m.unanswered or m.park or m.waiting)
        self.assertEqual((m.r(QUEUE,8),m.r(QUEUE+8,8)),(QUEUE,QUEUE))
        self.assertEqual(m.peripheral,[1,1])
        self.assertFalse(any(slot and bit==0 and admitted for slot,bit,admitted in m.stores))
        # The latch belongs to the original path even when a replacement
        # owner supplies different instance IDs midway through a wait.
        self.assertFalse(m.timer.allow(p.o.sink) or m.timer.allow(uid(self.route["gain"])) or
                         m.timer.allow(uid(self.route["control"])))
        if case=="ordinary":
            p.verified()
            self.assertEqual(len(p.bus.delivered),1)
            self.assertEqual(m.timer.status,IDLE_HELD)
            self.assertIsNone(p.cut_at)
            return
        self.assertFalse(p.bus.delivered)
        self.assertTrue(m.revoked and p.fenced and p.cut_at is not None)
        self.assertEqual(m.r(LEASE+16),0)
        self.assertEqual(p.g.p.state["phase"],CLOSED)
        self.assertEqual(p.recovered,case=="local_stop",(p.actions,p.reasons,p.recovery_reasons))
        self.assertFalse(any(op==VERIFY for op,*_ in p.audit))
        if p.recovered:
            self.assertTrue(p.prepared and p.failover)
            self.assertFalse(p.recovery_reasons)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
            self.assertEqual(m.timer.status,TRIPPED)
            standby=[t for t in m.tickets if t[0]==SPARE]
            self.assertTrue(standby)
            self.assertTrue(all(fresh!=old==m.parked_ticket for _,fresh,old in standby))
            self.assertEqual(len({x for x in p.actions}),len(p.actions))
            self.assertLess(p.rescue_end-p.cut_at,700000)

    def test_01_deadline(self):
        t=self.timer
        origin=(1<<33)+9000
        ident=pack("<Q6I",origin,0x43350002,37,1,0x21c0003,0x3240001,0)
        start=(origin+90)*1000
        def record(serial=8,opened=start,cleanup=0,caps=ALL):
            return ident+pack("<2Q8I",opened,cleanup,1,1,serial,0x701,0x41b0001,
                              0x32e0002,0x23c0003,caps)
        for offset in (0,1,19999,20000,20001,100000,5000000):
            t.reset()
            self.assertEqual(t.event(PIN,start,record()),WAITING)
            self.assertEqual(t.due,start+20000)
            self.assertFalse(t.allow(0x3240001))
            self.assertTrue(t.allow(0x3260001))
            self.assertEqual(t.event(FINISH,start+offset),IDLE_HELD if offset<20000 else TRIPPED)
            if offset>=20000:
                self.assertEqual(t.event(PIN,start+offset,record(9,start+offset)),TRIPPED)
                self.assertFalse(t.allow(0x3240001))
        for bit in range(6):
            t.reset()
            self.assertEqual(t.event(PIN,start,record(caps=ALL^(1<<bit))),LOCKED)
        for op,when,data,expect in (
            (PIN,start+1,record(9,start+1),LOCKED),(POLL,start-1,record(),LOCKED),
            (FINISH,start+1,record(9),LOCKED),(LOST_WORKER,start+1,record(),TRIPPED)):
            t.reset()
            t.event(PIN,start,record())
            self.assertEqual(t.event(op,when,data),expect)
        for opened,cleanup in (((origin+7999)*1000,0),(start+699000,start)):
            t.reset()
            self.assertEqual(t.event(PIN,opened,record(8,opened,cleanup)),WAITING)
            self.assertEqual(t.due,opened+1000)
            self.assertEqual(t.event(POLL,opened+1000),TRIPPED)
        RESULT["deadline_us"]=20000

    def test_02_ordinary(self):
        for i in (0,1):
            p=self.make(i)
            self.expect(p,"ordinary")
            self.assertEqual(p.actions,CMD[1:13])
            self.assertFalse(any(k==SPARE for k,*_ in p.m.tickets))

    def test_03_original_failures(self):
        rows=[]
        for i in (0,1):
            for short in (True,False):
                p=self.make(i)
                self.fault(p,short=short)
                self.expect(p,"local_stop")
                self.assertEqual(p.actions,CMD[1:13])
                start=(p.begin+70)*1000
                self.assertEqual(p.cut_at-start,20000)
                self.assertEqual(p.original_wake-start,100000 if short else 5000000)
                self.assertLess(p.rescue_end,p.original_wake)
                self.assertEqual(p.m.timeouts,[25 if short else 1250])
                rows.append(dict(slot=i,original_wait_us=p.original_wake-start,
                    trip_us=p.cut_at-start,stopped_us=p.rescue_end-start,
                    standby_queries=len(p.m.queries)-p.primary_queries,
                    modeled_message_us=p.standby_us,original_result_withheld=True))
        RESULT["replay"]=rows

    def test_04_interrupted_cleanup(self):
        positions=[]
        for op,count in ((PREPARED,1),(WATCH,1),(PULSE,1),(FENCE,2),(DROP,2),
                      (HALT,2),(RESTORE,3),(RELEASE,2),(DEC_STOP,3),(VERIFY,1)):
            for n in range(1,count+1):
                p=self.make()
                self.fault(p,op,n,True)
                self.expect(p,"local_stop")
                self.assertLess(p.rescue_end,p.original_wake)
                if op!=PREPARED: self.assertEqual(p.actions,CMD[1:13])
                positions.append([op,n])
        RESULT["interrupted_pairs"]=positions

    def test_05_startup(self):
        modes=("decoder-uid","codec","mode","data-drop-mode","drop-output-data","start","drop")
        for key in modes:
            p=self.make()
            m=p.m
            def fail(driver,uid,prop):
                if (driver.slot==STATE and driver.starting and driver.timer==driver.startup_timer
                        and prop==key):
                    driver.no_reply.add((uid,prop))
            m.fault_at_query=fail
            p.on_trip=lambda s:m.no_reply.clear()
            self.expect(p,"unresolved" if key==modes[0] else "local_stop")
            self.assertEqual(p.reasons,["startup-stopped"])
            if key==modes[0]:
                self.assertFalse(p.prepared)
                self.assertEqual(p.actions,CMD[1:5])
                self.assertEqual(p.recovery_reasons,["allocation-unverified"])
        RESULT["startup"]={"local_stop":modes[1:],"unknown_decoder_cutoff_only":True}

    def test_06_late_and_deferred(self):
        for ticks in (1,4,5,6,24):
            p=self.make()
            def fail_once(sender,op):
                if op==DROP:
                    sender.between=None
                    pair=(sender.ident[2],"mute-output")
                    sender.m.defer_ticks[pair]=ticks
                    def clear(dev,key,value):
                        if (dev,key)!=pair: sender.m.defer_ticks.clear()
                        return value
                    sender.m.read_filter=clear
            p.between=fail_once
            p.on_trip=lambda s:s.m.defer_ticks.clear()
            self.expect(p,"ordinary" if ticks<5 else "local_stop")
            self.assertFalse(p.m.timeouts)
            self.assertEqual(len(p.m.queries),len(p.m.arguments("response")))
            self.assertEqual(p.m.replied_early,ticks in (5,6))
            if ticks>=5:
                self.assertEqual(p.original_wake-p.cut_at,ticks*4000-20000)
                self.assertEqual(p.reasons,["lease-lost"])
        RESULT["deferred_reply_ms"]=[4,16,20,24,96]
        RESULT["older_ticket_completed_first_ms"]=[20,24]

    def test_07_two_missing_replies(self):
        for short in (True,False):
            p=self.make()
            self.fault(p,short=short,permanent=True)
            self.expect(p,"unresolved")
            self.assertTrue(p.prepared and p.m.secondary_expired)
            self.assertEqual(p.actions,CMD[1:6])
            self.assertEqual(p.last[1],(5,1,1,0,1,0))
            self.assertEqual(p.m.timeouts,[25 if short else 1250]*2)
            self.assertEqual(len(p.m.queries)-p.primary_queries,1)
            self.assertEqual(p.m.r(SECOND+16),0)
            self.assertEqual(p.cut_at,(p.begin+90)*1000)
        RESULT["both_unanswered"]={"wait_ms":[100,5000],"source_permission_revoked":True,
            "modeled_output_muted":True,"input_running":True,"verified_stop":False,
            "standby_queries":1}

    def test_08_owner_replaced(self):
        for fault in ("generation","epoch","decoder","lease","gain","receiver","timer","version",
                      "after-transfer-check"):
            p=self.make()
            self.fault(p)
            m=p.m
            def invalidate(sender):
                if fault=="generation": sender.generation+=1
                if fault=="epoch": sender.g.source_epoch+=1
                if fault=="decoder": m.w(DEC+0x24,p.o.decoder+1)
                if fault=="lease": m.w(LEASE+16,1)
                if fault=="gain": sender.ident[0]+=1
                if fault=="receiver": sender.g.receiver_muted=False
                if fault=="timer": sender.conditions^=32
                if fault=="version": m.w(LEASE+12,2)
                if fault=="after-transfer-check": m.w(SINK+0x30,p.ident[2]+1)
            if fault=="after-transfer-check": p.on_trip=invalidate
            else: m.before_trip=invalidate
            self.expect(p,"unresolved")
            self.assertFalse(p.prepared)
            self.assertEqual(p.actions,CMD[1:6])
            self.assertEqual(len(m.stores),3)
            self.assertFalse(any(k==SPARE for k,*_ in m.tickets))
        RESULT["unsafe_transfers_rejected"]=9

    def test_09_competing_output(self):
        for entry,args in ((HAL_HOLD,(0,)),(REAPPLY,(SINK,)),(HAL,(1,48000)),(0xc6e684,(2,0))):
            p=self.make()
            self.fault(p)
            m=p.m
            def race(sender):
                m.no_reply.clear()
                self.assertEqual(m.timer.status,TRIPPED)
                # Independent gate must refuse before the original gate
                # is even consulted. Force the format path's old shadow low.
                if entry in (HAL,0xc6e684):
                    from driver_transport import MUTE_ADDR
                    m.w(MUTE_ADDR[0],0)
                mark=len(p.gate_events)
                m.run(entry,*args)
                self.assertTrue(m.held_back)
                self.assertEqual(m.peripheral,[1,1])
                self.assertEqual(len(p.gate_events),mark)
            p.on_trip=race
            # An unrelated format change must withhold route teardown.
            self.expect(p,"unresolved" if entry in (HAL,0xc6e684) else "local_stop")
        RESULT["release_trials"]=4

    def test_10_standby_faults(self):
        for fault in ("start","drop","readback","decoder","slow","clock"):
            p=self.make()
            self.fault(p)
            m=p.m
            def fail(sender):
                m.no_reply.clear()
                if fault in ("start","drop"): m.reject.add((p.o.hdmi,fault))
                if fault=="readback": m.deny_read.add((p.o.hdmi,"drop"))
                if fault=="decoder": m.replies[p.ident[3],"decoder-uid"]=p.o.decoder+1
                if fault=="slow": p.standby_us=1500
                if fault=="clock": m.w(SECOND,m.r(SECOND,8)-1,8)
            p.on_trip=fail
            self.expect(p,"unresolved")
            self.assertNotIn("route",p.actions)
            self.assertNotIn("stop",p.actions)
            self.assertTrue(p.recovery_reasons)
        RESULT["standby_faults"]=6


if __name__=="__main__":
    DEST.unlink(missing_ok=True)
    result=unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(TimeoutTests))
    if not result.wasSuccessful(): sys.exit(1)
    sources=sorted([p for p in HERE.iterdir() if p.suffix in (".py",".c",".h")]
                   +[HERE/"audio-readback.json",HERE/"requirements.txt"])
    RESULT.update(groups=result.testsRun,deployable=False,device_tested=False,
        scope="Independent timer and two task contexts sharing the C5 queue. Simulated DSP, scheduling and output.",
        source_sha256_lf={p.name:sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                           for p in sources})
    DEST.write_text(json.dumps(RESULT,indent=2)+"\n",encoding="utf-8")
    print("Saved",DEST.name,RESULT["sessions"])
