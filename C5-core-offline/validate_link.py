"""End-to-end driver connection tests. Run locally with no device."""
from hashlib import sha256
import json
from pathlib import Path
from struct import pack
import sys
import unittest

DEST=Path(__file__).resolve().parent/"build/driver-validation.json"
if __name__=="__main__": DEST.unlink(missing_ok=True)

import validate as base
from audio_port import CMD,REAPPLY,HAL_HOLD,GET_MUTE,WATCH
from audio_readback import load_signal,describe
from build_device import build
from c5_link import LinkedDriver,ConnectedPort,compile_link,LEASE,REASONS
from driver_transport import SET,SCRATCH,MUTE_ADDR,CHIP_BRANCH,INACTIVE,WAIT_SHORT
from device_lab import OFFER,RESERVE,READY,FENCE,DROP,STATUS,STOPPED_VALUES
from firmware import HERE,load
from lg_audio import INPUT,SINK,DEC,HAL
from recovery import Guard,Identity
from policy import PROGRESS
from output import OutputPolicy

RESULT={}


class LinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        image,module=load()
        RESULT["companions"]=build()
        cls.binaries={k:(base.BUILD/("c5-"+k+".elf")).read_bytes() for k in ("stop","watch")}
        elf,RESULT["link"]=compile_link()
        cls.m=LinkedDriver(image,module,elf)
        RESULT["target"]={k:cls.m.target[k] for k in ("model","firmware","build_id",
                            "kernel_sha256","stock_module_sha256")}
        cls.pol=OutputPolicy(base.compile_policy(output_status=True))
        cls.route=describe(load_signal())
        RESULT["process_results"]={str(k):0 for k in (0,10,20,30)}

    def make(self,i=1,sink=0x03240001):
        self.pol.reset()
        self.m.reset(index=i,connected=False)
        o=Identity(37,i,self.m.r(INPUT+0x44),self.m.decoder_reply,sink)
        return ConnectedPort(Guard(self.m,self.pol,base.CORE,owner=o,fallback=base.FALLBACK),
                             self.binaries,self.route)

    def expect(self,p,status):
        self.assertEqual(p.run(),status,(p.actions,p.reasons,p.last))
        RESULT["process_results"][str(status)]+=1
        self.assertEqual(len(p.bus.delivered),int(status==10))
        if status in (0,10):
            p.verified()
            self.assertEqual(p.m.peripheral,[1,1])
            self.assertFalse(p.reasons or p.m.held_back or p.failover)
        if status==20:
            self.assertFalse(p.changed)
        if status==30:
            self.assertTrue(p.blocked or p.failover)

    def ready(self,p):
        for op in (OFFER,RESERVE,READY):
            self.assertIsNotNone(p.local(op))
        p.activate()
        self.assertFalse(p.blocked)

    def test_01_dsp_roundtrip(self):
        p=self.make()
        m=p.m
        ctl=p.ident[2]
        self.assertEqual(m.mute_output(32,1),0)
        self.assertEqual(m.sent[-1],(ctl,r"mute-output=1\mute-input=1"))
        self.assertEqual(m.query(ctl,"mute-output"),(0,1))
        self.assertEqual(len(m.arguments("response")),1)
        self.assertEqual(m.query(p.ident[3],"decoder-uid")[0],5)
        m.deny_read.add((ctl,"mute-output"))
        rc,word=m.query(ctl,"mute-output")
        self.assertNotEqual(rc,0)
        self.assertEqual(word,0xffffffff)
        self.assertEqual(len(m.arguments("response")),1)
        m.deny_read.clear()
        m.refuse_allocation=True
        self.assertNotEqual(m.query(ctl,"mute-output")[0],0)
        self.assertEqual(len(m.arguments("response")),1)
        m.refuse_allocation=False
        m.reject.add((ctl,"mute-output"))
        self.assertEqual(m.mute_output(32,0),0)
        self.assertEqual(m.get(GET_MUTE,14)[5],0)
        self.assertEqual(m.query(ctl,"mute-output"),(0,1))
        self.assertEqual(m.controller_mute,1)
        RESULT["stock_failed_send"]={"mixer_return":0,"cache":0,"DSP_readback":1,
             "error_replies_treated_as_values":False}

    def test_02_ordinary_and_protected_reapply(self):
        p=self.make()
        m=p.m
        # Outside the lease the original request reaches both test banks.
        m.run(HAL_HOLD,1)
        m.run(REAPPLY,SINK)
        self.assertEqual(m.peripheral,[0,0])
        self.assertEqual(m.stores[-3:],[(2,0,True),(1,0,True),(0,0,True)])
        p=self.make()
        self.assertTrue(p.local(OFFER))
        m.run(REAPPLY,SINK)
        self.assertEqual(m.mute_words(),(0,0,0))
        self.assertEqual(m.peripheral,[1,1])
        self.assertEqual(m.stores[-3:],[(2,0,False),(1,0,False),(0,0,True)])
        self.assertIsNone(p.local(RESERVE))
        self.assertTrue(p.blocked)
        RESULT["bank_test"]=dict(unguarded=[0,0],guarded=[1,1],stock_shadow_after=0,
            stock_stores_observed=3,modeled_peripheral_writes_denied=2)

    def test_03_linked_pair(self):
        for i in (0,1):
            for a,b in ((STATUS,PROGRESS),(PROGRESS,STATUS)):
                m=self.m
                p=self.make(i,0x03240001 if a==STATUS else 0x03240003)
                p.prepare().feed(50,a).feed(70,b)
                self.expect(p,10)
                self.assertEqual(p.actions,CMD[1:13])
                self.assertEqual(len(m.queries),len(m.arguments("response")))
                self.assertIn((p.ident[3],"decoder-uid"),m.queries)
                self.assertIn((p.ident[3],"codec=AC3"),m.sent)
                self.assertIn((p.o.hdmi,"codec=5"),m.sent)
                self.assertIn((p.o.hdmi,"data-drop-mode=2"),m.sent)
                self.assertEqual(m.sent[-1],(p.o.hdmi,"mode=0"))
                self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
        RESULT["successful_sessions"]=dict(total=4,slots=[0,1],both_arrival_orders=True,
                actions=p.actions,queries_last=len(m.queries),responses_last=len(m.arguments("response")),
                property_writes_last=len(m.sent),hardware_lock=False)

    def test_04_true_competing_requests(self):
        for event in ("reapply","mixer","gain","late","direct"):
            p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            m=p.m
            def issue():
                if event in ("reapply","late"):
                    m.run(REAPPLY,SINK)
                elif event=="mixer":
                    self.assertEqual(m.mute_output(32,0),0)
                elif event=="direct":
                    m.run(HAL_HOLD,0)
                else:
                    m.u.mem_write(SCRATCH+512,b"mute-output=%d\\mute-input=%d\0")
                    m.run(SET,p.ident[0],SCRATCH+512,0,0)
                self.assertEqual(m.peripheral,[1,1])
                self.assertTrue(m.held_back)
            p.bus.at(69 if event=="late" else 47,issue)
            self.expect(p,30)
            self.assertTrue(p.failover and p.fenced,event)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
            self.assertFalse(any(slot and not bit and admitted for slot,bit,admitted in m.stores))
        RESULT["competing_release_trials"]=5

    def test_05_owner_race(self):
        for case in ("controller","generation","nonce","clock","receiver","coherent","mute",
                     "late","revoked","missing","epoch"):
            p=self.make()
            m=p.m
            def intervene(sender,op):
                sender.between=None
                if case=="controller": m.w(SINK+0x30,0x032e0001)
                if case=="generation": sender.generation+=1
                if case=="nonce": m.w(LEASE+12,2)
                if case=="clock": m.w(LEASE,m.r(LEASE,8)-1,8)
                if case=="receiver": sender.g.receiver_muted=False
                if case=="coherent": m.w(MUTE_ADDR[1],0x80)
                if case=="mute": m.replies[p.ident[0],"mute-input"]=1
                if case=="late": m.w(LEASE,m.r(LEASE,8)+20001,8)
                if case=="revoked": m.w(LEASE+16,0)
                if case=="missing": sender.guard_available=False
                if case=="epoch": sender.g.source_epoch+=1
            p.between=intervene
            self.expect(p,20)
            self.assertFalse(p.actions or m.stores or m.sent,case)
        # The generation changes while the second read is in the DSP.
        p=self.make()
        m=p.m
        def change_at_last_read(dev,key,value):
            if len(m.queries)==18: m.w(LEASE+12,2)
            return value
        m.read_filter=change_at_last_read
        self.expect(p,20)
        self.assertEqual(p.reasons,["lease-lost"])
        self.assertFalse(p.actions or m.stores)
        RESULT["races_without_actuation"]=12

    def test_06_missing_evidence(self):
        for mask in range(7):
            p=self.make()
            p.caps^=1<<mask
            self.expect(p,20)
            self.assertEqual(p.reasons,["unbound"])
            self.assertFalse(p.actions)
        for kind in ("absent","zero","wrong","stale"):
            p=self.make().prepare().feed(50,PROGRESS)
            def change():
                k=p.ident[3],"decoder-uid"
                if kind=="absent": p.m.deny_read.add(k)
                if kind=="zero": p.m.replies[k]=0
                if kind=="wrong": p.m.replies[k]=p.ident[3]
                if kind=="stale": p.m.w(DEC+0x24,p.o.decoder+1)
            p.bus.at(47,change)
            self.expect(p,30)
            self.assertEqual(p.reasons,["decoder-identity"])
            self.assertEqual(p.actions,CMD[1:5])
        RESULT["required_capabilities"]=7
        RESULT["decoder_identity_failures"]=4

    def test_07_property_faults(self):
        for key in ("mute-input","mute-output","controller"):
            p=self.make()
            pair=(p.ident[2],"mute-output") if key=="controller" else (p.ident[0],key)
            p.m.reject.add(pair)
            self.expect(p,20)
            self.assertFalse(p.changed)
        for key in ("drop","start","codec","drop-output-data","mode","data-drop-mode"):
            p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            p.bus.at(47,lambda:p.m.stale.add((p.o.hdmi,key)))
            self.expect(p,30)
            self.assertTrue(p.blocked,key)
            self.assertFalse(p.bus.delivered)
        RESULT["ignored_property_writes"]=9

    def test_08_deadlines(self):
        timings=[]
        for us in (0,50,100,250,500,1000,2000):
            p=self.make()
            p.m.dsp_us=us
            ok=bool(p.local(OFFER))
            self.assertEqual(ok,us<=500)
            if not ok:
                self.assertEqual(p.reasons,["late"])
                self.assertFalse(p.m.stores or p.m.sent or p.actions)
            timings.append(dict(injected_us=us,accepted=ok,queries=len(p.m.queries),
                         simulated_elapsed_us=p.m.r(LEASE,8)-p.begin*1000,
                         max_pair_age_us=max(p.sampling_duration_us),
                         commands_before_decision=len(p.actions)))
        RESULT["synthetic_offer_cost"]=timings

    def test_09_independent_stop(self):
        for mode in ("controller","observer","lost"):
            p=self.make().prepare().feed(50,PROGRESS)
            def disconnect():
                if mode=="controller": p.bus.closed.add(("stop",3))
                elif mode=="observer": p.bus.process["watch"].finish(-1)
                else: p.peer_alive=False
            p.bus.at(47,disconnect)
            self.expect(p,30 if mode=="lost" else 0)
            self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
            self.assertEqual(p.failover,mode=="lost")
        RESULT["independent_stops"]=3

    def test_10_commit_once(self):
        p=self.make()
        m=p.m
        msg=p.sample_link(p.target+pack("<2I",OFFER,0))
        code,reply=m.link_call("c5_link_commit",msg)
        self.assertEqual((REASONS[code],any(reply)),("out-of-order",False))
        p=self.make()
        msg=p.sample_link(p.target+pack("<2I",OFFER,0))
        self.assertEqual(m.link_call("c5_link_prepare",msg),(0,bytes(152)))
        self.assertEqual(m.link_call("c5_link_commit",msg)[0],0)
        mark=m.stores[:]
        self.assertEqual(len(mark),3)
        code,reply=m.link_call("c5_link_commit",msg)
        self.assertEqual((REASONS[code],any(reply)),("out-of-order",False))
        self.assertEqual(m.stores,mark)
        RESULT["duplicate_commit_stores"]=0

    def test_11_versioned_reads(self):
        results=[]
        for versioned in (False,True):
            p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            m=p.m
            m.w(LEASE+24,int(versioned))
            self.expect(p,10)
            results.append(dict(versioned=versioned,queries=len(m.queries),writes=len(m.sent)))
            self.assertEqual(p.actions,CMD[1:13])
            if not versioned: original=m.sent[:]
            else: self.assertEqual(m.sent,original)
        self.assertLess(results[1]["queries"],results[0]["queries"])
        for change,expected in (("hidden","property-disagreement"),("reported","lease-lost"),
                                ("reassigned","lease-lost"),("veto","lease-lost")):
            p=self.make()
            m=p.m
            m.w(LEASE+24,1)
            self.assertTrue(p.local(OFFER))
            mark=len(m.sent),len(m.stores)
            count=len(m.queries)
            if change=="hidden":
                # Suppress the change notification. Commit still queries the DSP.
                m.replies[p.o.hdmi,"codec"]=5
            elif change=="reported":
                p.between=lambda *args:m.w(LEASE+24,2)
            elif change=="reassigned":
                m.w(LEASE+12,2)
            else:
                def inject_veto(dev,key,value):
                    if len(m.queries)-count==12: m.vetoed("bank",1)
                    return value
                m.read_filter=inject_veto
            self.assertIsNone(p.local(RESERVE))
            self.assertEqual(p.reasons,[expected],change)
            self.assertEqual(mark,(len(m.sent),len(m.stores)))
            if change=="hidden":
                self.assertEqual(m.queries[count:].count((p.o.hdmi,"codec")),1)
        RESULT["input_revision_experiment"]=results

    def test_12_cleanup_timing(self):
        runs=[]
        for mode in (0,1):
            p=self.make()
            for t,k in [(180,0),(200,1),(220,2),(240,PROGRESS),(260,STATUS)]: p.feed(t,k)
            p.m.w(LEASE+24,mode)
            p.m.dsp_us=250
            self.expect(p,10)
            self.assertEqual(p.actions,CMD[1:13])
            self.assertLessEqual(max(p.sampling_duration_us),20000)
            runs.append(dict(versioned=bool(mode),queries=len(p.m.queries),injected_us=250,
                    max_pair_age_us=max(p.sampling_duration_us),end_ms=p.bus.now-p.begin))
        # A stalled supervisor after the fence gets 100 ms from the last
        # valid reply. During that interval it is the only recovery owner.
        p=self.make()
        self.ready(p)
        p.bus.now+=10
        p.handle(p.bus,p.target+pack("<2I",FENCE,p.o.decoder))
        self.assertTrue(p.fenced)
        p.bus.now+=99
        p.pulse()
        self.assertFalse(p.failover or p.blocked)
        p.bus.now+=1
        p.pulse()
        self.assertTrue(p.failover and not p.blocked)
        self.assertFalse(p.bus.delivered)
        self.assertEqual(p.last,((1,)*8,STOPPED_VALUES,base.FALLBACK,0x7800))
        self.assertEqual(p.actions,CMD[1:13])
        RESULT["synthetic_full_runs"]=runs
        RESULT["supervisor_stall_ms"]=100

    def test_13_indirect_release(self):
        # The driver also writes the eARC banks from cached channel status.
        # Exercise each writer with an intact and a stale mute shadow.
        cases=[("pcm",HAL,(0,48000),0),("compressed",HAL,(1,48000),0),
               ("channels",0xc6e684,(2,0),0),("finish-a",0xc6dd90,(1,),0x24ae),
               ("finish-b",0xc6dd90,(1,),0x24b0)]
        for label,entry,args,branch in cases:
            for stale in (False,True):
                p=self.make()
                m=p.m
                self.assertTrue(p.local(OFFER))
                m.w(CHIP_BRANCH,branch)
                if stale: m.w(MUTE_ADDR[0],m.r(MUTE_ADDR[0])&~0x40000)
                m.stores.clear()
                mark=len(m.arguments("earc_mute"))
                m.run(entry,*args)
                self.assertEqual(len(m.arguments("earc_mute")),mark,label)
                self.assertEqual(m.peripheral,[1,1])
                self.assertEqual([s for s in m.stores if s[0]],[
                     (2,int(not stale),not stale),(1,int(not stale),not stale)],label)
                if stale:
                    self.assertEqual(len(m.held_back),2)
                    self.assertIsNone(p.local(RESERVE))
                else:
                    self.assertFalse(m.held_back)
        for index in (0,1):
            p=self.make()
            self.assertTrue(p.local(OFFER))
            p.m.peripheral[index]=0
            self.assertEqual(p.m.mute_words(),(1,1,1))
            self.assertIsNone(p.local(RESERVE))
            self.assertTrue(p.blocked)
        RESULT["indirect_bank_writes"]=dict(paths=[c[0] for c in cases],
            stale_shadow_trials=len(cases),intact_trials=len(cases),
            independent_peripheral_mismatches=2,actual_silence_measured=False)

    def test_14_property_waits(self):
        p=self.make()
        m=p.m
        m.w(INACTIVE,1,1)
        # An inactive transport can return zero without touching the word.
        self.assertEqual(m.query(p.ident[2],"mute-output"),(0,0xffffffff))
        self.expect(p,20)
        self.assertFalse(m.queries or m.sent or m.stores)
        deferred=[]
        for delay in (1,3):
            p=self.make()
            pair=p.ident[2],"mute-output"
            m.defer_ticks[pair]=delay
            ok=bool(p.local(OFFER))
            self.assertEqual(ok,delay==1)
            self.assertEqual(len(m.queries),len(m.arguments("response")))
            self.assertEqual(m.waited_ticks,m.queries.count(pair)*delay)
            self.assertFalse(m.timeouts)
            if not ok: self.assertFalse(m.sent or m.stores)
            self.assertEqual(max(p.sampling_duration_us),8000*delay)
            deferred.append(dict(controller_delay_ms=4*delay,accepted=ok,
                                 max_pair_age_us=max(p.sampling_duration_us)))
        waits=[]
        for flag,ticks in ((0,1250),(1,25)):
            p=self.make()
            pair=p.ident[2],"mute-output"
            m.w(WAIT_SHORT,flag,1)
            m.no_reply.add(pair)
            self.assertEqual(m.query(*pair),((-110)&0xffffffff,0xffffffff))
            self.assertEqual(m.timeouts,[ticks])
            self.assertFalse(m.arguments("response"))
            self.assertEqual(m.r(LEASE,8),ticks*4000)
            m.no_reply.clear()
            self.assertEqual(m.query(*pair),(0,0))
            p=self.make().prepare().feed(50,PROGRESS).feed(70,STATUS)
            def during_drop(sender,op):
                if op==DROP:
                    m.w(WAIT_SHORT,flag,1)
                    m.no_reply.add(pair)
            p.between=during_drop
            self.expect(p,30)
            self.assertEqual(p.reasons,["late"])
            self.assertEqual(m.timeouts,[ticks])
            self.assertEqual(p.actions,CMD[1:6])
            self.assertTrue(p.fenced and p.blocked)
            self.assertEqual(p.last[1],(5,1,1,0,1,0))
            self.assertEqual(m.peripheral,[1,1])
            waits.append(dict(short_wait=bool(flag),ticks=ticks,modeled_ms=ticks*4,
                          timeout_return=-110,stopped=False,muted_in_lab=True,delivered=False))
        RESULT["wait_model"]=dict(hz=250,missing_word_declined=True,
            delayed_replies=deferred,missing_replies=waits)

    def test_15_expiry(self):
        for when in ("setup","active","cleanup"):
            p=self.make()
            m=p.m
            if when=="setup":
                self.assertTrue(p.local(OFFER))
                p.bus.now=p.begin+249
                op,decoder=RESERVE,0
            else:
                self.ready(p)
                if when=="active":
                    p.bus.now=p.begin+7999
                    op,decoder=WATCH,p.o.decoder
                else:
                    self.assertTrue(p.local(FENCE,p.o.decoder))
                    p.bus.now+=699
                    op,decoder=DROP,p.o.decoder
            mark=(len(m.sent),len(m.stores))
            p.between=lambda *_:m.w(LEASE,m.r(LEASE,8)+1000,8)
            self.assertIsNone(p.local(op,decoder))
            self.assertEqual(p.reasons,["late"],when)
            self.assertEqual(mark,(len(m.sent),len(m.stores)))
        RESULT["expiry_during_second_read"]=["setup","active","cleanup"]


if __name__=="__main__":
    suite=unittest.defaultTestLoader.loadTestsFromTestCase(LinkTests)
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful(): sys.exit(1)
    RESULT.update(groups=result.testsRun,deployable=False,hardware_tested=False,
        scope="C5 driver and adapter in one private ARM64 CPU, synthetic DSP and peripheral, offline only",
        codes={0:"verified stop",10:"candidate after verified stop",20:"declined",30:"no verified result"})
    files=sorted([p for p in HERE.iterdir() if p.suffix in (".py",".h",".c")]
             +[HERE/"audio-readback.json",HERE/"requirements.txt"])
    RESULT["source_sha256_lf"]={p.name:sha256(p.read_bytes().replace(b"\r\n",b"\n")).hexdigest()
                                 for p in files}
    DEST.write_text(json.dumps(RESULT,indent=2)+"\n",encoding="utf-8")
    print("Saved",DEST.name,RESULT["process_results"])
