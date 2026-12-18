"""Private C5 driver replay, one layer below the ALSA and property wrappers.

The stock code produces the property messages, runs its completion callback
and fills the requested output word. Only the DSP replies, scheduler, heap,
string formatting and hardware banks are modeled here. There is no physical
memory, TV connection, kernel module or system-call interface.
"""
from unicorn import UC_HOOK_MEM_WRITE
from firmware import check
from audio_port import Driver
from lg_audio import LINK, SINK, X0, PC, LR, word_at
from output import OutputC5, BANKS, CTX

SET,GET,SYNC,RESPONSE=0xc06c20,0xc06e44,0xc06450,0xc054b4
MSG=0xc06330
SCRATCH=0x3100000
QUEUE=0x2267c80+0x8d8
READY_MAP=SCRATCH+0x1000
LOG=0x2267c80
MUTE_ADDR=(CTX+0x40,BANKS[24]+0x20,BANKS[40]+0x10)
DSP_EIO=0xfffffffb
WAIT_SHORT=0x25a2099
INACTIVE=0x25a1e60+0x70
WAIT_TIMEOUT=0x1000dc0
CHIP_BRANCH=0x24ab560

# Exact typed patterns consumed in the C5 audio replay. None are accepted
# from playback-controller messages.
KEYS=("drop","start","codec","mode","drop-output-data","data-drop-mode",
      "mute-input","mute-output","decoder-uid")


class BusDriver(Driver):
    scratch=SCRATCH
    nested=Driver.nested.union({SET,GET,SYNC,0xc1a0f0,0x879260})
    tracked={**Driver.tracked,SET:"property",GET:"get_property",RESPONSE:"response"}
    stubs={**Driver.stubs,0x7b500:"queue_init",0x7b824:"queue_wake",
           0x7b9c0:"wait_init",0x7ba90:"wait_prepare",0x7b9e4:"wait_finish"}
    helpers={0xfc5d40,0x1e1934,0x1e22a0,0x1e2fe0,0xfd3990,0xfd9590,MSG,WAIT_TIMEOUT}

    def __init__(self,image):
        super().__init__(image)
        for loc in MUTE_ADDR:
            self.u.hook_add(UC_HOOK_MEM_WRITE,self._bank,begin=loc,end=loc+3)

    def reset(self,*a,**kw):
        self.arbiter=None
        self.peripheral=[0,0]
        self.stores=[]
        self.replies={}
        self.queries=[]
        self.sent=[]
        self.reject=set()
        self.stale=set()
        self.deny_read=set()
        self.no_reply=set()
        self.unanswered=set()
        self.timeouts=[]
        self.waited_ticks=0
        self.defer_ticks={}
        self.waiting=None
        self.remaining=None
        self.refuse_allocation=False
        self.held_back=[]
        self.read_filter=None
        self.formatted=None
        super().reset(*a,**kw)
        self.w(LOG,0)
        self.w(LOG+0x50,READY_MAP,8)
        self.w(READY_MAP+0x88,0,8)
        self.w(QUEUE,QUEUE,8)
        self.w(QUEUE+8,QUEUE,8)
        self.w(INACTIVE,0,1)
        self.w(WAIT_SHORT,0,1)
        self.w(CHIP_BRANCH,0)

    def account_wait(self,ticks):
        self.waited_ticks+=ticks

    def wait(self,u,pc,ticks):
        check(pc==0xc065e0 and ticks>0,"unplanned property wait")
        if not self.waiting:
            ticket=self.r(QUEUE,8)
            check(ticket in self.unanswered,"unexpected missing reply")
            self.unanswered.remove(ticket)
            self.timeouts.append(ticks)
            self.account_wait(ticks)
            return 0
        value,ticket,delay=self.waiting
        self.waiting=None
        check(0<delay<ticks and ticket==self.r(QUEUE,8),"invalid queued reply")
        self.account_wait(delay)
        self.remaining=ticks-delay
        return self.complete(u,pc,value,ticket)

    def vetoed(self,channel,unit):
        self.held_back.append((channel,unit))

    def _bank(self,u,kind,address,size,value,data):
        check(size==4 and address in MUTE_ADDR,"unknown eARC store")
        slot=MUTE_ADDR.index(address)
        bit=(value>>18)&1
        # Observe the original bus transaction untouched. The separately
        # modeled peripheral consumes only admitted requests. The two bank
        # mirrors and driver cache can still record a denied request.
        passed=True
        if slot:
            passed=bool(bit or self.arbiter is None or self.arbiter("earc",0))
            if passed:
                self.peripheral[slot-1]=bit
            else:
                self.vetoed("bank",slot)
        self.stores.append((slot,bit,passed))

    def _text(self,addr):
        x=addr-LINK if addr>=LINK else addr
        raw=bytes(self.u.mem_read(x,128))
        check(0 in raw,"unterminated audio string")
        return raw.split(b"\0")[0].decode("ascii")

    def _format(self,args):
        dst,cap,fmt,ap=args[:4]
        pattern=self._text(fmt)
        # The stock kernel formatter is outside the audio fixture. Only the
        # simple substitutions found in the pinned audio calls are modeled.
        top=self.r(ap+8,8)
        off=self.r(ap+24)
        check(off==0xffffffd0,"unexpected variadic argument layout")
        items=pattern.split("%")
        message=items[0]
        for i,part in enumerate(items[1:]):
            check(i<6 and part[0] in "sdu","unmodeled DSP format "+pattern)
            v=self.r(top-48+8*i,8)
            if part[0]=="s": value=self._text(v)
            else:
                value=v&0xffffffff
                if part[0]=="d" and value>=1<<31: value-=1<<32
            message+=str(value)+part[1:]
        encoded=message.encode("ascii")
        check(len(encoded)<120,"property length")
        if dst:
            check(dst==self.scratch+4 and cap==len(encoded)+1,"formatter bounds")
            self.u.mem_write(dst,encoded+b"\0")
            self.formatted=(pattern,message)
        return len(encoded)

    def _set(self,uid,buf,size):
        check(buf==self.scratch and self.r(buf)+5==size and 5<=size<=128,"set envelope")
        raw=bytes(self.u.mem_read(buf+4,size-4))
        spec,message=self.formatted
        check(raw==message.encode()+b"\0","incorrect property payload")
        self.formatted=None
        pairs=[s.split("=",1) for s in message.split(chr(92))]
        check(all(len(p)==2 for p in pairs),"property grammar")
        values=[(key,int(v) if v.lstrip("-").isdigit() else v) for key,v in pairs]
        self.props.append((uid,spec,values[0][1]))
        self.sent.append((uid,message))
        if any((uid,k) in self.reject for k,v in values):
            return DSP_EIO
        if any(k in ("mute-input","mute-output") and v==0 for k,v in values):
            if self.arbiter and not self.arbiter("dsp",uid):
                self.vetoed("property",uid)
                return DSP_EIO
        for key,value in values:
            if (uid,key) not in self.stale:
                self.replies[uid,key]=value
                if uid==self.r(SINK+0x30) and key=="mute-output":
                    self.controller_mute=value
        return 0

    def _mail(self,u,pc,args):
        _,kind,_,uid,buf,size,done,ticket=args
        if pc==0xc06d50:
            check(kind==0x10180004 and not done and not ticket,"set command")
            return self._set(uid,buf,size)
        check(pc==0xc06584 and kind==0x10170020 and done==RESPONSE and
              ticket==self.r(QUEUE,8) and buf==self.scratch and 1<=size<=32,"get envelope")
        key=self._text(buf)
        check(key in KEYS and len(key)+1==size,"property name")
        self.queries.append((uid,key))
        pair=uid,key
        if pair in self.no_reply:
            # Transport accepted the message, but no completion ever runs.
            self.unanswered.add(ticket)
            return 0
        if pair in self.deny_read or pair not in self.replies:
            return DSP_EIO
        value=self.replies[pair]
        if self.read_filter:
            value=self.read_filter(uid,key,value)
        if not isinstance(value,int) or not 0<=value<=0xffffffff:
            return DSP_EIO
        if pair in self.defer_ticks:
            check(self.waiting is None,"unexpected concurrent request")
            self.waiting=value,ticket,self.defer_ticks[pair]
            return 0
        return self.complete(u,pc,value,ticket)

    def complete(self,u,pc,value,ticket):
        # Run the original response, either inline or during the virtual
        # wait. Only the test scheduler and the DSP response are synthetic.
        u.reg_write(X0,value)
        u.reg_write(X0+1,0)
        u.reg_write(X0+2,0)
        u.reg_write(X0+3,ticket)
        u.reg_write(LR,pc+4)
        u.reg_write(PC,RESPONSE)
        return None

    def _instruction(self,u,pc,size,data):
        if pc==0xc065e4 and self.remaining is not None:
            # Simulate schedule_timeout returning its unused ticks after
            # the original callback woke the waiting request.
            u.reg_write(X0,self.remaining)
            self.remaining=None
        if 0xc06450<=pc<0xc06f88:
            ins=word_at(self.image,pc)
            if (ins&0xfc000000)==0x94000000:
                dst=pc+4*((ins&0x1ffffff)-(ins&0x2000000))
                if dst in self.helpers:
                    a=tuple(u.reg_read(X0+i) for i in range(8))
                    if dst==WAIT_TIMEOUT:
                        rc=self.wait(u,pc,a[0])
                    elif dst==0xfc5d40:
                        rc=len(self._text(a[0]))
                    elif dst in (0x1e1934,0x1e22a0):
                        self.u.mem_write(self.scratch,bytes(256))
                        rc=0 if self.refuse_allocation else self.scratch
                    elif dst==0x1e2fe0:
                        check(a[0]==self.scratch,"test heap mismatch")
                        rc=0
                    elif dst==0xfd3990:
                        check(a[0]==self.scratch and a[2]<=32,"test get buffer")
                        self.u.mem_write(self.scratch,bytes(u.mem_read(a[1],a[2])))
                        rc=self.scratch
                    elif dst==0xfd9590:
                        rc=self._format(a)
                    else:
                        rc=self._mail(u,pc,a)
                    if rc is not None:
                        u.reg_write(X0,rc)
                        u.reg_write(LR,pc+4)
                        u.reg_write(PC,pc+4)
                    return
            if pc not in (GET,SET) and (ins&0xfc000000)!=0x94000000:
                return
        # Use the real property wrapper, not Driver's earlier mock return.
        OutputC5._instruction(self,u,pc,size,data)

    def query(self,unit,key):
        check(key in KEYS,"unsupported read")
        loc=SCRATCH+512
        self.u.mem_write(loc,key.encode()+b"\0")
        self.w(loc+160,0xffffffff)
        rc=self.run(GET,unit,loc,loc+160)
        check(self.r(QUEUE,8)==QUEUE==self.r(QUEUE+8,8),"unfinished property request")
        return rc,self.r(loc+160)

    def seed(self,unit,props):
        for k,v in props.items():
            check(k in KEYS,"unknown property")
            self.replies[unit,k]=v
