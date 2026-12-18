"""Offline AArch64 Linux process harness. All file descriptors, time and
syscalls are simulated. Unsupported system calls terminate the test.
"""
from collections import defaultdict, deque
from heapq import heappop, heappush
from io import BytesIO
from struct import pack, unpack
from itertools import count

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_INTR
from unicorn.arm64_const import UC_ARM64_REG_X0 as X0, UC_ARM64_REG_SP as SP, UC_ARM64_REG_PC as PC
from firmware import check

POLLIN,HUP=1,16
STACK=0x40000000
TOP=STACK+0x40000


class Process:
    def __init__(self, bus, role, blob):
        self.bus,self.role=bus,role
        self.exit=self.wait=None
        self.hung=False
        f=ELFFile(BytesIO(blob))
        check(f["e_machine"]=="EM_AARCH64" and f["e_type"]=="ET_EXEC" and
              f.little_endian and f.elfclass==64,"not a Linux ARM64 executable")
        self.u=u=Uc(UC_ARCH_ARM64,UC_MODE_ARM)
        pages=set()
        phdr=None
        for seg in f.iter_segments():
            check(seg["p_type"] not in ("PT_INTERP","PT_DYNAMIC"),"external loader")
            if seg["p_type"]!="PT_LOAD":
                continue
            a,n=seg["p_vaddr"],seg["p_memsz"]
            check(0<a<a+n<STACK and n<0x200000,"invalid segment")
            if seg["p_offset"]==0:
                phdr=a+f["e_phoff"]
            for p in range(a & ~4095,a+n,4096):
                if p not in pages:
                    u.mem_map(p,4096)
                    pages.add(p)
            u.mem_write(a,seg.data())
        u.mem_map(STACK,TOP-STACK)
        u.mem_write(TOP-64,b"c5-test\0")
        u.mem_write(TOP-32,bytes(range(16)))
        # One argv, empty environment, Linux ELF auxv with deterministic test entropy.
        init=[1,TOP-64,0,0,3,phdr,4,f["e_phentsize"],5,f.num_segments(),6,4096,
              9,f["e_entry"],11,1000,12,1000,13,1000,14,1000,23,0,25,TOP-32,31,TOP-64,0,0]
        u.mem_write(TOP-512,pack("<%dQ"%len(init),*init))
        u.reg_write(SP,TOP-512)
        u.reg_write(PC,f["e_entry"])
        u.hook_add(UC_HOOK_INTR,self.syscall)

    def ret(self,value):
        self.u.reg_write(X0,value & ((1<<64)-1))

    def run(self):
        self.u.emu_start(self.u.reg_read(PC),0,count=250000)
        check(self.wait or self.exit is not None,"process kept running without a bounded wait")

    def syscall(self,u,intr,_):
        check(intr==2,"unexpected CPU exception")
        a,b,c,d,e,_,_,_,nr=[u.reg_read(X0+i) for i in range(9)]
        self.bus.calls.add(nr)
        if nr in (93,94):  # exit, exit_group
            self.finish(a)
            u.emu_stop()
            return
        if nr==96:  # set_tid_address
            return self.ret(101)
        if nr==113:  # clock_gettime
            check(a==7,"requires CLOCK_BOOTTIME")
            t=self.bus.now + self.bus.skew[self.role]
            u.mem_write(b,pack("<qq",t//1000,t%1000*1000000))
            return self.ret(0)
        if nr==209:  # getsockopt
            check(b==1 and c in (3,39) and bytes(u.mem_read(e,4))==pack("<I",4),
                  "unexpected socket type check")
            k=self.bus.types.get((self.role,a),5)
            u.mem_write(d,pack("<I",1 if c==39 else k))
            return self.ret(0)
        if nr==73:  # ppoll
            check(0<b<=3 and c,"invalid timeout")
            sec,ns=unpack("<qq",u.mem_read(c,16))
            check(sec==0 and 0<=ns<=20000000 and not ns%1000000,"blocking wait")
            self.wait=(a,b,self.bus.now+ns//1000000)
            u.emu_stop()
            return
        if nr==206: # sendto
            check(d==0x4040 and 0<c<=128,"send flags/length")
            sent=self.bus.send(self.role,a,bytes(u.mem_read(b,c)))
            return self.ret(c if sent else -32)
        if nr==207: # recvfrom
            check(d==0x60 and 0<c<=2224,"recv flags/length")
            q=self.bus.data[self.role,a]
            if not q:
                return self.ret(0 if (self.role,a) in self.bus.closed else -11)
            buf=q.popleft()
            u.mem_write(b,buf[:c])
            return self.ret(len(buf))
        raise AssertionError((self.role,nr,a,b,c,d))

    def finish(self,status):
        self.exit=status
        self.wait=None
        self.bus.closed.add(("stop",4) if self.role=="watch" else ("watch",3))

    def resume(self):
        if self.exit is not None or self.hung:
            return False
        if self.wait:
            addr,n,until=self.wait
            count=0
            for i in range(n):
                at=addr+8*i
                fd,events,_=unpack("<ihh",self.u.mem_read(at,8))
                check(events==POLLIN,"unexpected poll event")
                k=self.role,fd
                mask=(POLLIN if self.bus.data[k] else 0)|(HUP if k in self.bus.closed else 0)
                self.u.mem_write(at+6,pack("<h",mask))
                count+=int(mask!=0)
            if not count and until>self.bus.now:
                return False
            self.wait=None
            self.ret(count)
        self.run()
        return True

class Lab:
    """Cooperative scheduler for two separate ELF processes and local queues."""
    origin=(1<<33)+9000  # exercise boot times beyond a 32-bit millisecond counter

    def __init__(self, binaries, endpoint):
        self.now=self.origin
        self.data=defaultdict(deque)
        self.closed,self.calls=set(),set()
        self.skew=defaultdict(int)
        self.types={}
        self.times,self.serial=[],count()
        self.process={k:Process(self,k,v) for k,v in binaries.items()}
        self.endpoint=endpoint
        self.notices=[]
        self.delivered=[]
        self.records=[]

    def at(self,offset,fn):
        heappush(self.times,(self.origin+offset,next(self.serial),fn))

    def send(self,who,fd,buf):
        if (who,fd) in self.closed:
            return False
        if (who,fd)==("stop",5):
            self.records.append((self.now-self.origin,unpack("<I",buf[32:36])[0]))
            return self.endpoint(self,buf)
        if (who,fd)==("stop",3):
            self.delivered.append((len(self.records),unpack("<Q6IQ10I",buf)))
        elif (who,fd)==("watch",3):
            self.notices.append(unpack("<Q6IQ10I",buf))
            self.data["stop",4].append(buf)
        else:
            check((who,fd)==("stop",4),"unrecognized fd")
            self.data["watch",3].append(buf)
        return True

    def execute(self):
        guardian=self.process["stop"]
        for _ in range(4000):
            while self.times and self.times[0][0]<=self.now:
                heappop(self.times)[2]()
            if any(p.resume() for p in self.process.values()):
                continue
            if guardian.exit is not None:
                return guardian.exit
            times=[p.wait[2] for p in self.process.values() if p.wait and not p.hung]
            if self.times:
                times.append(self.times[0][0])
            check(times and self.now<min(times)<=self.origin+9000,"process did not stop")
            self.now=min(times)
        raise AssertionError("excessive polling")
