"""Reopen the validated silent track promptly once the LG advertises DTS again."""
from option_resident import source_for
from option_probe import observer
from earc_probe import observe_levels
from fedora_probe import checked,check,get,sys,OUT,probe,re
from fast_owner import fast,once
def reopen(codec,delay,hold=0):
    check(codec in ("DTS","DTS_HD") and delay in (500,1000,2000,4500) and hold in (0,120,180),"timing and codec")
    b=source_for(codec,"speaker").decode("ascii")
    b=once(b,"elif now-seen>=10.5:",f"elif now-seen>={delay/1000}:")
    b=once(b,"            return link()==EDID",'''            if link()!=EDID:return False
            msg("reopen",[round(time.monotonic()-t,4),round(time.monotonic()-seen,4)])
            return True''')
    if delay<2000:
        # DRM can expose the new bytes before ALSA reports a usable sink.
        # Wait for the actual ELD, then still run both endpoint checks.
        b=once(b,"            device()","""            eld=Path("/proc/asound/card2/eld#0.0").read_text()
            if not (re.search(r"eld_valid\\s+1",eld) and "LG TV SSCR2" in eld and "] DTS\\n" in eld and "] DTS-HD" in eld):
                msg("eld_pending",[round(now-seen,4),"LG TV SSCR2" in eld,"] DTS-HD" in eld])
                must(now-seen<4,"no LG audio endpoint")
                continue
            device()""")
    if hold:b=once(b,"min(deadline,t+32)","min(deadline,t+"+str(hold+32)+")")
    check("deadline=t+4" in b and b.count("time.monotonic()+4")==1 and b.count("device()")==3 and b.count('cmd=["aplay"')==1,"lease")
    compile(b,"<prompt source>","exec")
    return b.encode("ascii")

def monitor(codec,path):
    check(path in ("speaker","earc"),"isolated route")
    x=observer(codec,path) if path=="speaker" else observe_levels(codec)
    b=once(x.decode("ascii"),'else 36)','else 27)')
    compile(b,"<short return>","exec")
    return b.encode("ascii")

def active(n,prepare):
    check(re.fullmatch("auto[0-9]+",n),"owner")
    f=OUT/("fed-"+n+".active")
    check(f.read_text()==checked(prepare()[0]) and not f.with_suffix(".fault").exists() and
          not f.with_suffix(".stop").exists(),"no owner")
def run(pipe,pin,tag,codec,mode,delay,n):
    check(re.fullmatch("fast-[a-z0-9-]+",tag),"tag")
    active(n,fast)
    probe(pipe,pin,tag,codec,mode,n,observer=monitor(codec,mode),player_factory=lambda c:reopen(c,int(delay)))
if __name__=="__main__":run(*sys.argv[1:])
