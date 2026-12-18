"""Single temporary session via the unmodified upstream eARC package.
Separate TV process owns the normal stop, even when the reader stalls.
Never touches an app lease, raw kernel memory, EDID bytes or service files.
"""
import re
MODULE="/sys/module/earc_route"

def statnum(name):
    x=raw(MODULE+"/parameters/"+name)
    require(re.fullmatch(rb"\d{1,10}\n?",x) and int(x)<=0xffffffff,"counter")
    return int(x)

def check_active(initial):
    c=read_counters()
    for k in ("gate_opened_by_us","mix_clears","hd_status_seen","calls_seen"):
        c[k]=statnum(k)
    expected=dict(mode=7,selftest_passed=1,gate_open=1,gate_opened_by_us=1,
        probe_registered=1,input_probes_registered=2,hd_probes_registered=2,
        mute_registered=1,app_route=0,app_overrides=0,mix_clears=0,hd_name_fixes=0,
        format_changes=0)
    if globals().get("VLC_MA",False) and not initial and c["hd_name_fixes"]:
        # On this C5 the stock audio label table has six entries. The HD
        # driver records a label substitution on accepted HD status 7.
        require(c["input_starts"]>0 and c["hd_name_fixes"]<=c["hd_status_accepts"],
                "unmatched HD output label")
        expected["hd_name_fixes"]=c["hd_name_fixes"]
    require(all(c[k]==v for k,v in expected.items()),"driver scope")
    if initial:
        require(all(c[k]==0 for k in ("input_starts","input_properties","overrides",
            "calls_matched","hd_status_accepts","mute_fixes")),"already active")
    if globals().get("VLC_MANUAL",False):
        # A manual session has multiple tracks. Keep the per-transition
        # checks, including monotonic counters and the exact scope above.
        current=tuple(c[key] for key in ("input_starts","calls_matched","mute_fixes"))
        previous=(0,0,0) if initial else check_active.last
        require(all(0<=now-old<=limit for now,old,limit in zip(current,previous,(1,5,8))),
                "unexpected activity during track transition")
        if globals().get("VLC_MA",False):
            fixes=0 if initial else check_active.fixes
            require(0<=c["hd_name_fixes"]-fixes<=1,"unexpected HD label count")
            check_active.fixes=c["hd_name_fixes"]
        check_active.last=current
    else:
        require(c["input_starts"]<=1 and c["calls_matched"]<=5 and c["mute_fixes"]<=8,
                "unexpected activity")
    return c

def delta(before):
    new=audit_log()
    require(new[:len(before)]==before,"audio log rolled over")
    return new[len(before):]

def timed_stop(log,start,end,stock_words):
    """Check only the independently timed removal, never infer a playback
    event from it. Fail closed if kernel timestamps do not share our clock."""
    if not stock_words or not 0<end-start<=4000000:return False
    messages=[]
    for row in log:
        if "earc_route: " not in row:continue
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\]\s+",row)
        if not m:return False
        t=int(m[1])*1000000+int(m[2])
        if start<=t<=end:messages.append((t,row.split("earc_route: ",1)[1].strip()))
    if len(messages)!=2 or messages[0][0]>=messages[1][0]:return False
    return [v for _,v in messages]==["DTS gate restored result=0 words now "+stock_words,"unloaded"]

def send_result(fd,value):
    msg=(json.dumps(value,separators=(",",":"))+"\n").encode("ascii")
    require(len(msg)<4000,"report too long")
    os.write(fd,msg)

def receive_result(fd,limit):
    require(select.select([fd],[],[],limit)[0],"session timer")
    msg=os.read(fd,4096)
    require(msg.endswith(b"\n") and msg.count(b"\n")==1,"session ended")
    return json.loads(msg)

def invoke_package(folder,flag):
    require(flag in ("--check","--dts-hd"),"driver command")
    p=subprocess.run(["/bin/sh",folder+"/earc-route-load.sh",flag],
          cwd=folder,env=CLEAN_ENV,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
          stderr=subprocess.PIPE,timeout=8)
    out=p.stdout.decode("ascii","replace")
    require(p.returncode==0 and not p.stderr and "other-tool:" not in out and "REFUSED" not in out
            and "FAILED" not in out,"publisher loader declined")
    return out

def driver_owner(folder,request,reply,old,vlc=False):
    result=dict(active=False,removed=False,restored=False)
    owned=None
    tried=False
    release_start=release_end=None
    try:
        require(audio_absent() and audit_log()==old,"another driver")
        tried=True
        out=invoke_package(folder,"--dts-hd")
        require("PASSTHROUGH ACTIVE (mode=7) selftest=1 gate_open=1" in out,"no session")
        owned=os.stat(MODULE).st_ino
        evidence=delta(old)
        require(sum(s.startswith("DTS passthrough active ") for s in evidence)==1 and
                sum("self-test result=" in s and s.endswith(": ok") for s in evidence)==2,
                "missing active checks")
        init=check_active(True)
        result["active"]=True
        began=CLOCK()
        send_result(reply,dict(ready=True,initial=init,window=began))
        # The owner enforces the hard limit. The repeating clip also has
        # independent rolling deadlines for the Onn, session and profile.
        lifetime=36 if vlc else (23 if EXTENDED_CORE else 10)
        if vlc and globals().get("VLC_REPEAT",False):
            data=repeat_release(request,lifetime,True)
        else:data=os.read(request,1) if select.select([request],[],[],lifetime)[0] else b""
        result["requested"]=data==b"R"
        if not result["requested"]:
            grace=33000000 if vlc else 6200000
            time.sleep(max(0,(began+grace-CLOCK())/1e6))
        result["open_us"]=CLOCK()-began
    except BaseException as exc:
        result["error"]=type(exc).__name__+" "+str(exc)[:80]
    finally:
        try:
            if tried and os.path.isdir(MODULE):
                # If the loader failed its final readback, require its unique
                # fresh activation and this package's ownership before stop.
                if owned is None:
                    require(sum(s.startswith("DTS passthrough active ") for s in delta(old))==1,
                            "could not attribute driver")
                    owned=os.stat(MODULE).st_ino
                require(os.stat(MODULE).st_ino==owned and statnum("mode")==7 and
                        statnum("gate_opened_by_us")==1 and statnum("app_route")==0,
                        "changed driver owner")
                release_start=CLOCK()
                p=subprocess.run(["/sbin/rmmod","earc_route"],env=CLEAN_ENV,
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=4)
                require(p.returncode==0,"normal removal refused")
                release_end=CLOCK()
            result["removed"]=audio_absent()
            original=[s.partition(" words=")[2] for s in old if s.startswith("hdmi gate stock(returns 0) ")]
            try:
                messages=delta(old)
            except ValueError:
                require(result["active"] and result["requested"] and result["removed"] and original
                        and release_start and release_end,"unattributed removal")
                rows=subprocess.check_output(["dmesg"],stdin=subprocess.DEVNULL,env=CLEAN_ENV,
                        stderr=subprocess.PIPE,timeout=1).decode("ascii","replace").splitlines()
                require(timed_stop(rows,release_start,release_end,original[-1]),"no matching timed removal")
                result.update(unloaded=True,restored=True,unchanged=False,
                              timed_removal=[release_start,release_end])
            else:
                result["unloaded"]=messages.count("unloaded")==1
                restored=[s.partition("words now ")[2] for s in messages if s.startswith("DTS gate restored result=0 words now ")]
                result["restored"]=bool(original and original[-1] and restored==[original[-1]] and
                                         result["unloaded"] and messages[-1:]==["unloaded"])
                result["unchanged"]=not result["active"] and not any(s.startswith(
                    ("DTS gate opened","DTS passthrough active")) for s in messages)
            result["stopped_us"]=CLOCK()
        except BaseException as e:result["stop_error"]=str(e)[:100]
        try:send_result(reply,dict(done=result))
        finally:os._exit(0)

def core_evidence(rows,stats):
    # Input mute recovery is expected for the matched decoder only. Independent
    # eARC mute checks run in the sampler and during the return to PCM.
    keep=[s for s in rows if s.startswith(("hd status ","pass match ","HDMI type ",
           "HDMI start enabled ","HDMI DTS bypass ","DTS format changed "))]
    accepted=[s for s in keep if s.endswith(": accepted")]
    matched=[s for s in keep if s.startswith("pass match ")]
    fixed=[s for s in keep if s.startswith("HDMI DTS bypass ")]
    starts=[s for s in keep if s.startswith("HDMI start ")]
    props=[s for s in keep if s.startswith("HDMI type ")]
    scoped=bool(
      starts==["HDMI start enabled for decoder 1"] and stats["input_starts"]==1 and
      0<len(props)==stats["input_properties"] and all(s=="HDMI type 4 codec 0 -> 5" for s in props) and
      len(fixed)==stats["mute_fixes"] and all(re.fullmatch(
        r"HDMI DTS bypass (unmuted|mute reapplied) for decoder 1",s) for s in fixed) and
      0<len(matched)==stats["calls_matched"]==stats["overrides"] and
      all(re.fullmatch(r"pass match index=1 codec-arg=\d+ bypass-arg=\d+ adec1-codec=48",s) for s in matched)
      and not any(re.search(r"refus|failed|format changed|stock kernel already",s,re.I) for s in rows))
    event=bool(scoped and 0<len(accepted)==stats["hd_status_accepts"] and all(re.fullmatch(
      r"hd status codec=5 output-type=3 matched=1 adec0-codec=\d+ started=0 adec1-codec=48 started=1 decoder=1: accepted",s)
      for s in accepted) and keep.index(matched[0])<keep.index(accepted[0]))
    return dict(scope=scoped,event5=event,lines=keep[:38])

class EarcSession:
    vlc=False
    expected_mute=1
    def __init__(self,cli,driver):
        self.payload=(cli,driver)
        self.folder=None
        self.pid=None
        self.safe=True
    def prepare(self,r):
        self.ev=r["driver"]=dict(removed=False,ram_clear=False)
        current=stock()
        stock_ok(current)
        base=current["after"]
        self.ev["flags"]=int(raw("/proc/sys/kernel/tainted"))
        self.folder=tempfile.TemporaryDirectory(prefix="c5-core-",dir="/tmp")
        d=self.folder.name
        # The kernel ring can wrap even during a single evening. Obtain
        # a stock reference in this profile, immediately before the load.
        with tempfile.TemporaryDirectory(dir=d) as tmp:
            self.ev["audit"]=audit_once(tmp,self.payload,base)
        file_bytes(d,"earc-route-load.sh",self.payload[0],CLI_SHA)
        obj=file_bytes(d,"earc_route-5.4.ko",self.payload[1],AUDIO_SHA)
        layout=module_record(obj)
        require(layout["size"]==896 and layout["entries"]=={"init_module":336,"cleanup_module":824}
            and layout["vermagic"]=="5.4.268 SMP preempt mod_unload aarch64","wrong driver")
        require(os.access("/sbin/rmmod",os.X_OK) and "CHECK OK:" in invoke_package(d,"--check"),
                "no normal lifecycle")
        self.before=audit_log()
        require(any(s.startswith("hdmi gate stock(returns 0) ") for s in self.before),
                "no stock diagnostic for this boot")
        compare(base,snapshot(),0)
        return base
    def enter(self,base,r):
        a,b=os.pipe()
        c,d=os.pipe()
        self.pid=os.fork()
        if self.pid==0:
            try:
                os.close(b)
                os.close(c)
                # Do not keep a duplicate of the Onn control socket.
                for n in os.listdir("/proc/self/fd"):
                    if n.isdigit() and int(n)>2 and int(n) not in (a,d):
                        try:os.close(int(n))
                        except OSError:pass
                driver_owner(self.folder.name,a,d,self.before,self.vlc)
            finally:os._exit(1)
        self.safe=False
        self.cmd=b
        self.rx=c
        os.close(a)
        os.close(d)
        msg=receive_result(c,9)
        if "done" in msg:
            self.ev.update(msg["done"])
            raise ValueError("driver declined")
        self.ev.update(msg)
        for i in range(2):
            row=snapshot()
            compare(base,row,self.expected_mute)
            r["hold"].append(row)
            time.sleep(.035)
        check_active(True)
        require(CLOCK()-msg["window"]<700000,"late activation")
    def finish(self,r):
        try:
            if self.pid is not None:
                try:
                    if self.ev.get("ready"):
                        self.ev["held_pcm"]=settled(r["base"],self.expected_mute,CLOCK()+1300000)
                        counters=check_active(False)
                        self.ev["counters"]=counters
                        try:observations=delta(self.before)
                        except ValueError:
                            self.ev.update(playback_log_incomplete=True,scope=None,event5=None)
                        else:self.ev.update(core_evidence(observations,counters))
                finally:
                    try:
                        if self.ev.get("ready"):os.write(self.cmd,b"R")
                    except OSError:pass
                    os.close(self.cmd)
                    if "stopped_us" not in self.ev:
                        self.ev.update(receive_result(self.rx,43 if self.vlc else (29 if EXTENDED_CORE else 15))["done"])
                    os.close(self.rx)
                    os.waitpid(self.pid,0)
                    self.safe=bool(audio_absent() and self.ev["removed"] and
                        (self.ev["restored"] or self.ev.get("unchanged")))
                    require(self.safe and self.ev.get("requested"),"normal driver return unconfirmed")
        finally:
            if self.folder:
                self.folder.cleanup()
                self.ev["ram_clear"]=not os.path.lexists(self.folder.name)
            self.ev["removed"]=audio_absent()
            self.ev["flags_after"]=int(raw("/proc/sys/kernel/tainted"))
