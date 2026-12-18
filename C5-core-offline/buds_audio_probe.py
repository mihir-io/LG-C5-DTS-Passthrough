"""Short listening check with the receiver on its existing settings and the Buds off-ear."""
from buds_probe import monitor,probe,sys,check,re
from buds_tone import audible,once
from fast_probe import active
from buds_owner import assemble_buds

def listen(codec):
    b=monitor(codec).decode("ascii")
    b=once(b,'        while CLOCK()-t<4550000:','''        sent=False
        while CLOCK()-t<7650000:''')
    b=once(b,'            time.sleep(.48)', '''            if (not sent and snap.get("playing") and actual.get("soundOutput")=="bt_soundbar"
                    and events[-1][2][2]==["Off","1"]):
                print('"buds_active"',flush=True)
                sent=True
            time.sleep(.42)''')
    b=once(b,"t+5000000-CLOCK()","t+8100000-CLOCK()")
    b=once(b,'watch_route(r,18 if CODEC=="PCM" else 36)','watch_route(r,25 if CODEC=="PCM" else 32)')
    b=once(b,'row[0]-r["signal"][-1][0]>=630000','row[0]-r["signal"][-1][0]>=325000')
    if codec=="PCM":
        b=once(b,"t<7650000","t<15400000")
        b=once(b,"t+8100000-CLOCK()","t+16000000-CLOCK()")
        b=once(b,'watch_route(r,25 if CODEC=="PCM" else 32)','watch_route(r,34 if CODEC=="PCM" else 32)')
    check(b.count("setSystemSettings")==1 and b.count("/connect ")==1 and
          all(k not in b for k in ("setConfigs","updateEdid","setVolume","setMute","removePairedDevice","insmod")),"observer scope")
    compile(b,"<confirmed Bluetooth>","exec")
    return b.encode("ascii")

def run(pipe,pin,tag,codec,n=None):
    check(re.fullmatch("chirp-[a-z]+[0-9]+",tag) and ((codec=="PCM")== (not n)),"test")
    if n:active(n,assemble_buds)
    probe(pipe,pin,tag,codec,"bt_audio",n,observer=listen(codec),player_factory=audible)
if __name__=="__main__":run(*sys.argv[1:])
