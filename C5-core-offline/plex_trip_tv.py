"""One HDMI 1 comparison. The child owns both menu return and history."""
def send_phase(label,payload):
    print(json.dumps([label,payload],separators=(",",":")),flush=True)

def record_window(before):
    r=dict(start=CLOCK(),instance=before["inode"],menu=before["menu"],path=PATH,
           rows=[],signal=[],out=[],ports_seen=[],errors=[])
    signal_sample(r)
    return r

def control_end(r):
    signal_sample(r)
    r["end"]=CLOCK()
    after=device_active()
    require(after["inode"]==r["instance"],"driver changed")
    r["verified"]=after

def first_window(r):
    watch_route(r,2.4)
    signal_sample(r)
    require(len(r["rows"])>=5 and all(s[1:5]==["DTS_HD","192000","HDMI_PORT3","1"] and
            s[7:10]==["0","On","0"] for s in r["rows"][-5:]),"no DTS-HD at input")
    sig=r["signal"][-1]
    require(sig[2]>r["signal"][0][2] and sig[3:7]==[DTS_LINK,"eARC","1","1"]
            and int(sig[7]) and int(sig[8]) and sig[9:]==["DTS_HD","192000"] and
            any("eARC Output Format : 1, 192000" in s for s in r["out"]),
            "no new DTS-HD acceptance and eARC output")
    require(device_active()["inode"]==r["instance"],"changed before test")
    if PATH=="listen" or r.get("reopen"):return
    k,original,away=PATHS[PATH]
    require(r["menu"]==REF["menu"] and r["menu"][k]==original and
            r["menu"]["soundOutput"]=="external_arc" and r["menu"]["eArcSupport"]=="on","unexpected menu")
    require({original,away}<=set(choices(k)) and r["menu"]["prevSoundOutput"] in choices("prevSoundOutput"),
            "setting unavailable")
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(rd)
        try:trip_owner(wr,PATH,r["menu"],5)
        finally:os._exit(0)
    os.close(wr)
    try:
        watch_route(r,30)
    finally:
        try:
            require(select.select([rd],[],[],12)[0],"menu timeout")
            r["events"],problems=json.loads(os.read(rd,4096))
            r["errors"].extend(problems)
        finally:
            os.close(rd)
            r["menu_owner"]=os.waitpid(pid,0)[1]>>8
    r["returned_menu"]=sound_items()
    require(r["returned_menu"]==r["menu"] and foreground()==HOME,"menu restoration")

def observe_plex():
    for sig in (signal.SIGHUP,signal.SIGPIPE):signal.signal(sig,signal.SIG_IGN)
    first=device_active()
    r=record_window(first)
    send_phase("start",first)
    if not select.select([0],[],[],39)[0] or os.read(0,1)!=b"P":return
    try:
        first_window(r)
        control_end(r)
    except Exception as e:r["errors"].append(type(e).__name__+" "+str(e)[:120])
    send_phase("natural",r)
    if r["errors"] or PATH=="listen":return
    if not select.select([0],[],[],25)[0] or os.read(0,1)!=b"A":return
    x=record_window(first)
    try:
        require(device_active()["inode"]==r["instance"],"profile changed before Play")
        send_phase("ready",x["start"])
        watch_route(x,15)
        control_end(x)
    except Exception as e:x["errors"].append(str(e)[:100])
    send_phase("assisted",x)
    if x["errors"] or not TRY_BACK or not select.select([0],[],[],35)[0] or os.read(0,1)!=b"R":return
    j=record_window(first)
    j["reopen"]=True
    send_phase("title",j["start"])
    if not select.select([0],[],[],34)[0] or os.read(0,1)!=b"P":return
    try:
        first_window(j)
        watch_route(j,6)
        control_end(j)
    except Exception as e:j["errors"].append(str(e)[:100])
    send_phase("reopened",j)

observe_plex()
