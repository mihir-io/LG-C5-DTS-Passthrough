"""Run the original HDMI 3 trials against the revised session only."""
from fast_probe import monitor,active,reopen,sys,probe,re,check
from dwell_probe import long_monitor,DWELL
from timing_owner import repaired
from mixed_probe import mixed_observer,mixed_program

def run(pipe,pin,tag,codec,mode,delay,n):
    check(re.fullmatch("time-[a-z0-9-]+",tag),"timing tag")
    active(n,repaired)
    if mode=="mixed":
        check(codec=="DTS_HD" and delay=="0","mixed test")
        probe(pipe,pin,tag,codec,"mixed",n,observer=mixed_observer(),player_factory=mixed_program)
    elif mode in ("optical","speaker"):
        check(delay=="500","extended test")
        probe(pipe,pin,tag,codec,"extended",n,observer=long_monitor(codec,mode),
              player_factory=lambda c:reopen(c,500,DWELL))
    else:
        check(mode=="earc" and delay in ("500","2000"),"quick test")
        probe(pipe,pin,tag,codec,mode,n,observer=monitor(codec,mode),player_factory=lambda c:reopen(c,int(delay)))
if __name__=="__main__":run(*sys.argv[1:])
