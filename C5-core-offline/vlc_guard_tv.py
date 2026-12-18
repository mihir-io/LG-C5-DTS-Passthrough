"""Shared checks for this C5's passive VLC observation and return to PCM."""
def lines(path):
    return raw(path).decode("ascii").splitlines()

def snapshot():
    s=read_state()
    return dict(row=s,underflow=int(s[-1]))

def identity(s):
    return s["row"][1:12]

def observed(s):
    return int(s["row"][9])

def pcm_ok(s):
    return identity(s)==["PCM","48000","HDMI_PORT3","1","PCM","2","0","On","0","1","2"]

def compare(base,row,bit):
    require(bit==0 and pcm_ok(base) and pcm_ok(row) and
            row["underflow"]==base["underflow"],"PCM, output mute or counter changed")

def settled(base,bit,end):
    stable=[]
    require(bit==0 and pcm_ok(base),"unexpected initial route")
    while CLOCK()<end:
        try:
            s=snapshot()
            require(pcm_ok(s),"PCM not back")
            if stable and s["underflow"]!=stable[0]["underflow"]:stable=[]
            stable.append(s)
            if len(stable)==3:return stable
        except (KeyError,ValueError):stable=[]
        time.sleep(.09)
    raise ValueError("no stable unmuted PCM")

def preview():
    return dict(samples=settled(snapshot(),0,CLOCK()+1400000))

def preflight():
    system_check()
    require(audio_absent() and os.access("/sbin/rmmod",os.X_OK),"driver state")
    before=profile_snapshot(ORIGINAL)
    trial_db(before["db"])
    stock_ok(stock())
    require(not any(x.startswith("c5-core-") for x in os.listdir("/tmp")),"earlier files")
    return dict(before=before,pcm=preview()["samples"],flags=int(raw("/proc/sys/kernel/tainted")),
                ram_clear=True,absent=audio_absent())

def notify(tag,data):
    print(json.dumps([tag,data],separators=(",",":")),flush=True)
