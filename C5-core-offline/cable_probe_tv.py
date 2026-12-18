"""Read the three physical links on a shared clock. Only HDMI selection is writable."""
def physical():
    ans=[]
    for n in (3,2,1):
        src=raw("/proc/lgtv-driver/hdmi_status/hdmi.p%d"%n).decode("ascii","replace")
        d=dict(l.split(":",1) for l in src.splitlines() if ":" in l)
        ans.append([d.get(k) for k in ("link_hdmi_5v","link_hpd","link_video_width")])
    return ans

def msg(k,v):print(json.dumps([k,v],separators=(",",":")),flush=True)

def return_guard():
    rd,wr=os.pipe()
    pid=os.fork()
    if not pid:
        os.close(wr)
        try:
            until=CLOCK()+579000000
            while CLOCK()<until and select.select([rd],[],[],14)[0]:
                c=os.read(rd,1)
                if c==b"D":os._exit(0)
                if c!=b"K":break
            back_home()
            os._exit(2)
        except BaseException:os._exit(3)
    os.close(rd)
    return pid,wr

def soft(fn):
    try:return fn()
    except Exception:return None

def read_more(r):
    t=CLOCK()
    a=soft(lambda:luna_audio("getARCState")) or {}
    menu=soft(sound_items) or {}
    dig=[soft(lambda:edid_digest(i)) for i in range(1,5)]
    caps=sorted(x.get("hexSAD","") for x in a.get("advancedEarcCapability",[]) or [])
    msg("signal",[t,foreground(),a.get("arcActivation"),caps,menu,dig,CLOCK()])
    for item in audio_events():
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]",item)
        if m and int(m[1])*1000000+int(m[2])>=r["start"] and item not in r["seen"]:
            r["seen"].add(item)
            msg("out",item)

def watch_cables():
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGPIPE,signal.SIG_IGN)
    system_check()
    r=dict(start=CLOCK(),instance=live_id(),seen=set())
    require(r["instance"] and foreground()==LG1 and pcm_ok(snapshot()),"baseline")
    x=controls()
    require(all(x[k]==REF[k] for k in ("services","menu","cache")) and
            all(x[k]==v for k,v in PROFILE.items()),"unexpected profile")
    require(all(p[0]=="1" for p in physical()),"before link")
    pid,fd=return_guard()
    try:
        msg("ready",[r["start"],r["instance"],physical()])
        deadline=CLOCK()+12000000
        last=0
        active=False
        while CLOCK()<deadline and CLOCK()-r["start"]<560000000:
            row=selected_audio()
            h=values("hdmi")
            data=[h.get(k) for k in ("HDMIConnected","AudioData","N","CTS","Codec","SamplingRate")]
            msg("rows",[row,physical(),data,output_ports(),live_id(),accept_count()])
            require(live_id()==r["instance"],"driver instance changed")
            if row[0]-last>1100000:
                read_more(r)
                last=row[0]
            if not select.select([0],[],[],.155)[0]:continue
            ch=os.read(0,1)
            if not ch or ch==b"F":break
            if ch==b"S" and not active:
                require(foreground()==LG1 and lg_app("launch",3)["ok"],"HDMI 3 selection")
                active=True
                msg("switch",CLOCK())
            elif ch==b"K":
                deadline=CLOCK()+10000000
                os.write(fd,b"K")
            else:raise ValueError("unknown command")
    finally:
        try:
            back_home()
            os.write(fd,b"D")
        except Exception as e:msg("errors","return "+str(e)[:96])
        finally:
            os.close(fd)
            status=os.waitpid(pid,0)[1]>>8
        msg("home",[status,foreground(),read_state(),live_id(),physical()])
try:watch_cables()
except Exception as exc:msg("errors",type(exc).__name__+" "+str(exc)[:110])
