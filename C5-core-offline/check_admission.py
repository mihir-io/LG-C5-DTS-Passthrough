"""Compare C5 decoder admissions in the existing offline fixture. No device access."""
from firmware import load,check
from lg_audio import C5,X0,CODEC,AUDIO,GATE,LINK

class Admission(C5):
    def _instruction(self,u,pc,size,data):
        if pc==CODEC+0xd0:
            check(u.reg_read(X0)==0,"stock gate")
            u.reg_write(X0,self.answer)
        super()._instruction(u,pc,size,data)

def compare_admission():
    image,_=load()
    # Direct ARM64 calls or tail branches. Does not resolve indirect calls.
    words=memoryview(image[:len(image)//4*4]).cast("I")
    references=[4*i for i,v in enumerate(words) if
                v&0x7c000000==0x14000000 and ((v+i)&0x3ffffff)==GATE//4]
    check(references==[CODEC+0xcc] and image.count((LINK+GATE).to_bytes(8,"little"))==0,
          "recheck capability call sites")
    m=Admission(image)
    def one(slot,codec,flag):
        m.reset(index=slot,rate=192000)
        m.answer=flag
        rc=m.ctl(CODEC,codec)
        check(m.gates==[flag],"unexpected admission trace")
        return rc,m.calls,m.props,bytes(m.u.mem_read(AUDIO,0x600))
    rows=[]
    for codec in (21,48,51):
        for slot in (0,1):
            stock,enabled=[one(slot,codec,flag) for flag in (0,1)]
            check((stock==enabled)==(codec==21) and stock[0]==(0 if codec==21 else 0xffffffff)
                  and enabled[0]==0,"unexpected codec decision")
            rows.append(dict(slot=slot,codec=codec,same=stock==enabled,
                             stock_rc=stock[0],enabled_rc=enabled[0]))
    return rows

if __name__=="__main__":
    print(compare_admission())
