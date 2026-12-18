"""C5-side bounded hold. Loss of the observing process also releases the menu child."""
from fast_probe import reopen,active,once,sys,probe,observer,check,re
from dwell_owner import extended
from buds_probe import monitor as wireless
DWELL=180

def long_monitor(codec,path):
    check(codec in ("DTS","DTS_HD") and path in ("speaker","optical","buds"),"trial")
    bt=path=="buds"
    b=(wireless(codec) if bt else observer(codec,"speaker")).decode("ascii")
    if path=="optical":
        b=once(b,"PATH='speaker'","PATH='optical'")
        b=once(b,"TARGET=('soundOutput', 'external_arc', 'tv_speaker')","TARGET=('soundOutput', 'external_arc', 'external_optical')")
    b=once(b,"def option_child(fd,old):",'''DWELL_SECONDS=180
def option_child(fd,old,abort):''')
    # An abort or parent death closes this pipe. No renewals can extend the deadline.
    b=once(b,"    rd,wr=os.pipe()\n    pid=os.fork()\n    if not pid:\n        os.close(rd)\n        try:option_child(wr,old)",
           '''    ctrl,abort=os.pipe()
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(abort)
        os.close(rd)
        try:option_child(wr,old,ctrl)''')
    b=once(b,'    os.close(wr)\n    try:\n        watch_route(r,18 if CODEC=="PCM" else 36)\n    finally:',
             '''    os.close(wr)
    os.close(ctrl)
    try:
        watch_route(r,DWELL_SECONDS+31)
    finally:
        os.close(abort)''')
    b=once(b,"select.select([rd],[],[],51)","select.select([rd],[],[],232)")
    if bt:
        start=b.index('        while CLOCK()-t<4550000:')
        end=b.index('    except Exception as e:errors.append',start)
        b=b[:start]+'''        samples=0
        while CLOCK()-t<DWELL_SECONDS*1000000:
            snap=buds_status(a)
            actual=bt_read("com.webos.service.audio","getSoundOutput")
            obs=[snap,actual.get("soundOutput"),read_state()[8:10]]
            require(buds_active(snap) and actual.get("soundOutput")=="bt_soundbar" and
                    obs[2]==["Off","1"] and foreground()==LG3,"Bluetooth changed")
            if not samples or samples%10==0 or CLOCK()-t>174000000:note("bluetooth",obs)
            samples+=1
            remaining=(t+DWELL_SECONDS*1000000-CLOCK())/1000000
            require(not select.select([abort],[],[],min(2.5,max(0,remaining)))[0],"Bluetooth hold interrupted")
        note("checks",samples)
''' +b[end:]
    else:
        b=once(b,'        time.sleep(max(0,(t+5_000_000-CLOCK())/1e6))',
           '''        require(not select.select([abort],[],[],max(0,(t+DWELL_SECONDS*1000000-CLOCK())/1e6))[0],
                "hold interrupted")''')
    check(b.count("setSystemSettings")==1 and b.count("os.close(abort)")==2 and
          not any(v in b for v in ("service_update(","setConfigs","updateEdid","removePairedDevice","insmod")),"hold scope")
    compile(b,"<extended sound output>","exec")
    return b.encode("ascii")

def run(pipe,pin,tag,codec,mode,n):
    check(re.fullmatch("hold-[a-z0-9-]+",tag),"tag")
    active(n,extended)
    probe(pipe,pin,tag,codec,"extended",n,observer=long_monitor(codec,mode),player_factory=lambda c:reopen(c,500,DWELL))
if __name__=="__main__":run(*sys.argv[1:])
