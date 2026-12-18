"""Fedora playback restarts once when the LG's trial EDID reappears.
EDID decisions on the C5 have no dependency on the source program.
"""
from fedora_source import program, check, STOCK
from fedora_resident import once
from hashlib import sha256
AUTO="7a6a50033f75e3049c7ce3d62cda668e582e99e3c25246bf5f5adddf2a863517"
OPT="0012be7a31ff7b1c5043535c287808c14414e1495b950f03fef47bcd934fea3e"

WAIT='''
def wait_edid():
    t=time.monotonic()
    deadline=t+4
    seen=None
    last=None
    while time.monotonic()<min(deadline,t+26):
        if select.select([0],[],[],.15)[0]:
            if os.read(0,1)!=b"K":return False
            deadline=time.monotonic()+4
        now=time.monotonic()
        val=link()
        must(val==EDID or val in EXPECTED,"unidentified EDID")
        if val!=last:
            msg("edid",[round(now-t,3),val])
            last=val
        if val!=EDID:
            seen=None
        elif seen is None:
            seen=now
        elif now-seen>=1.2:
            device()
            if not select.select([0],[],[],.55)[0] or os.read(0,1)!=b"K":return False
            return link()==EDID
    return False

if __name__=="__main__":
    if main() and wait_edid():main()
'''
def automatic_player(codec):
    check(codec in ("DTS","DTS_HD"),"encoded only")
    b=program(codec).decode()
    expected=(sha256(b"").hexdigest(),AUTO,OPT,STOCK)
    b=once(b,"if not good or dig!=EDID:break","if not good or dig!=EDID:return good and dig in EXPECTED")
    b=once(b,'if __name__=="__main__":main()', "EXPECTED="+repr(expected)+"\n"+WAIT)
    check("updateEdid" not in b and b.count('cmd=["aplay"')==1 and b.count("device()")==3,"player scope")
    compile(b,"<Fedora automatic EDID check>","exec")
    return b.encode()
