"""One source process watches the AMD connector. The PC never reissues a playback command."""
from fedora_source import program,check,STOCK
from fedora_resident import once
from renew_source import OPT,AUTO,sha256

RETRY=r'''
def wait_for_port():
    t=time.monotonic()
    now=t
    until=t+5
    released=not TEST_HOLD
    appearance=None
    last=None
    changed=False
    reduced=False
    while now<min(t+470,until):
        if select.select([0],[],[],.115)[0]:
            c=os.read(0,1)
            if c==b"C" and TEST_HOLD and not released:
                released=True
                msg("operator",True)
            elif c!=b"K":return False
            until=time.monotonic()+5
        now=time.monotonic()
        h=link()
        must(h==EDID or h in TRANSIENT,"unknown display")
        if h!=last:
            msg("edid",[round(now-t,3),h])
            last=h
        if h!=EDID:changed=True
        if h in REDUCED:reduced=True
        if not (changed and released and h==EDID):
            appearance=None
            continue
        if appearance is None:appearance=now
        # The C5 publishes the new EDID several seconds before the physical
        # eARC link locks on a speaker return. No TV or host readiness signal.
        limit=8.0 if reduced else 1.6
        if now-appearance>=limit:
            device()
            if link()!=EDID:continue
            msg("reopening",[round(now-t,3),limit])
            return True
    return False

if __name__=="__main__":
    msg("owner",os.getpid())
    why=main()
    if why=="lost" and wait_for_port():
        SPAN=14
        if main()=="complete":
            device()
            CODEC,PIN,DATA=CORE
            SPAN=13
            if main()=="complete":msg("complete",os.getpid())
'''
def source_program(hold=True):
    hd=program("DTS_HD").decode("ascii")
    co=program("DTS").decode("ascii")
    import ast
    def constants(s):
        return {k:ast.literal_eval(v) for k,v in (l.split("=",1) for l in s.splitlines()[:4])}
    raw=constants(co)
    check(raw["EDID"]==constants(hd)["EDID"],"same source")
    header="TEST_HOLD=%r\nSPAN=485\nTRANSIENT=%r\nREDUCED=%r\nCORE=%r\n"%(
        hold,(sha256(b"").hexdigest(),STOCK,AUTO,OPT),(STOCK,AUTO,OPT),tuple(raw[k] for k in ("CODEC","PIN","DATA")))
    hd=once(hd,'start+90','start+SPAN')
    hd=once(hd,'                if data!=b"K":break','                if data!=b"K":return "stop"')
    hd=once(hd,'                if not good or dig!=EDID:break',
            '''                if dig!=EDID and dig in TRANSIENT:return "lost"
                if not good or dig!=EDID:return "stop"
        if time.monotonic()>=start+SPAN and time.monotonic()<deadline:return "complete"
        return "timeout"''')
    hd=once(hd,'if __name__=="__main__":main()',RETRY)
    s=header+hd
    compile(s,"<self reopening Fedora source>","exec")
    check(s.count('cmd=["aplay"')==1 and not any(c in s for c in ("updateEdid","set-default-sink","setConfigs")),"scope")
    return s.encode("ascii")
