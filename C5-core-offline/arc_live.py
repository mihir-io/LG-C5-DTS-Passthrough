"""Short, explicitly invoked Fedora to HDMI 3 to Yamaha ARC experiment."""
import json
import queue
import re
import subprocess
import threading
import time

from advert_fedora import CALL, observe
from advert_read import source, ssh, stamp
from arc_edid import digest, layout, rebuild
from arc_guard import arc_link, arc_signal, arc_event
from arc_stock import (CARRIERS, check_control, nhk_frames, run_stock, source_program,
                       tv_library, fedora_result)
from arc_supervisor import Trial, FOURTH, dynamic_control, stable_stock, yamaha_probe
from fedora_source import Peer
from firmware import HERE, check
from vlc_package import bundle

DIR = HERE / "build/regular-arc"


def controls(pcm="pcm03", dd="dd01"):
    def read(tag):
        check(re.fullmatch("[a-z0-9-]{1,28}",tag), "record name")
        return json.loads((DIR/(tag+".json")).read_text())
    tr = Trial(read(pcm),read(dd))
    check(dynamic_control(tr.base,tr.plan) and not layout(tr.plan.stock).speaker and
          layout(tr.plan.trial).audio.hex()=="290957071507503d04c0", "unexpected dynamic profile")
    return tr


def receiver():
    # The Intel GPU is cabled to the RX-V571, separate from the ATI source.
    return subprocess.check_output(CALL+["cat /sys/class/drm/card0-HDMI-A-3/edid"],timeout=8)


def path_for(tag):
    check(re.fullmatch("[a-z0-9-]{1,28}",tag),"trial name")
    dest = DIR/(tag+".json")
    check(not dest.exists(),"capture exists")
    return dest


def library(t):
    # Preserve the existing package, diagnostic and independent removal owner.
    v = bundle(True).decode("ascii")
    head, args = v.split("vlc_trial(VideoSession(")
    check(args.rstrip().endswith("))"),"package arguments")
    head = head[:head.index('"""TV-side temporary HDMI profile.')]
    check(source("core_session.py") in head, "lifecycle changed")
    # The package prints output[129], the byte written by output_set_earc_on.
    # Require the exact regular ARC reading. The separate physical switch must
    # also be on, with an active output edge and the same 48 kHz PCM clock.
    expected = "output==[3,0,2,48000,1]"
    check(head.count(expected)==1, "diagnostic layout")
    head = head.replace(expected,"output==[3,0,2,48000,0]")
    head = head.replace("arc-callback=[01] result=0","arc-callback=1 result=0")
    arc = tv_library(True)
    extras = arc[arc.index("def sound_call("):arc.index("def stock_switch(")]
    subset = {k:t.base[k] for k in ("menu","controls","services","cache","state","info","db")}
    links = [digest(bytes.fromhex(b)) for b in t.base["ports"]]
    head += ("\nimport shlex\nEXTENDED_CORE=True\nBASELINE=%r\nLINKS=%r\n"%(subset,links))
    head += extras+"\n"+source("arc_runtime_tv.py")+"\n"
    check(not any(k in head for k in ("setConfigs","setSystemSettings","updateEdid","restart",
          "apply_audio(","cset","amixer","/dev/snd","dot_module","/proc/aaudio")) and
          head.count('["/sbin/rmmod","earc_route"]')==1, "driver boundary")
    return head, "EarcSession("+args.rstrip()[:-1]


def diagnostic_program(trial):
    head, driver = library(trial)
    check("def profile_owner(" not in head,"diagnostic scope")
    code = head+"\nprint(json.dumps(arc_diagnostic("+driver+")))\n"
    compile(code,"<ARC diagnostic>","exec")
    return code.encode("ascii")


def verify_return(trial,s,source):
    arc_link(s,1)
    check(stable_stock(trial.base,s) and source["edid"]==trial.plan.stock.hex()
          and source["digest"]==trial.plan.hashes[0],"baseline not restored")
    arc_signal(s["sample"],1,"PCM",0,digest(bytes.fromhex(s["ports"][0])))


def diagnostic(pipe,pin,tag):
    dest = path_for(tag)
    t = controls()
    program = diagnostic_program(t)
    r = dict(utc=stamp(), errors=[], nhk_before=nhk_frames())
    try:
        r["receiver"] = receiver().hex()
        check(yamaha_probe(t.base,t.plan,bytes.fromhex(r["receiver"])), "wrong receiver")
        check(observe()["digest"]==t.plan.hashes[0],"wrong source")
        run = subprocess.run(ssh(pipe,pin),input=program,timeout=55,capture_output=True)
        if run.returncode:
            r["failure"] = run.stderr.decode("ascii","replace")[-470:]
            raise ValueError("TV diagnostic process stopped")
        r["tv"] = json.loads(run.stdout)
        r["fed_after"] = observe()
        r["nhk_after"] = nhk_frames()
        verify_return(t,r["tv"]["after"],r["fed_after"])
        check(not r["tv"]["errors"] and all(r["tv"]["driver"].get(k)
              for k in ("audit","removed","ram_clear")),"diagnostic incomplete")
        return r
    except Exception as e:
        r["errors"].append(str(e)[:125])
        raise
    finally:
        with dest.open("x") as f:
            json.dump(r,f,indent=2)


def generated_profile(t):
    """Predict LG's HDMI 3 state using the measured outward and return switches."""
    after=json.loads((DIR/"post03.json").read_text())["tv"]
    before=t.base
    ref={k:after[k] for k in ("info","controls","menu","state","services","cache")}
    check(all(ref[k]==before[k] for k in ("menu","state")) and ref["cache"][0]==before["cache"][0] and
          after["db"]==before["db"] and ref["info"]["earcSADs"]=="2c0957071507503d1ec05f7e07",
          "different ARC topology")
    # The service IDs and cache timestamp belong to the current boot's two
    # validated stock controls. Each later snapshot must match those values.
    ref.update(services=before["services"],cache=before["cache"])
    raw=[bytes.fromhex(p) for p in before["ports"]]
    added=[bytes.fromhex(v) for v in
           ("2c0957071507503d1ec05f7e07","2f0957071507503d1ec05f7e07670400","2c0957071507503d1ec05f7e07")]
    lg=[rebuild(row,a,b"") for row,a in zip(raw,added)]
    check([p.hex() for p in lg]==after["ports"][:3] and digest(raw[3])==FOURTH[0],"non-audio change")
    # Only the newly selected input and HDMI 2 have been republished yet.
    rows=ref["controls"]["data"]
    rows.sort(key=lambda v:v["inputPort"],reverse=True)
    check([v["inputPort"] for v in rows]==[3,2,1],"input record order")
    rows[2]=dict(next(v for v in before["controls"]["data"] if v["inputPort"]==1))
    ref["links"]=[digest(raw[0]),digest(lg[1]),digest(lg[2]),FOURTH[1]]
    ref["hdmi1"]=digest(lg[0])
    return ref


def trial_program(t, guarded=False, auto=None, *, switching=False, experiment=None):
    head, driver = library(t)
    original, trial = (layout(raw).audio.hex() for raw in (t.plan.stock,t.plan.trial))
    check((original,trial)==("26095707150750","290957071507503d04c0"),"profile scope")
    if experiment:
        from arc_limit import limited_profile,active_extension
        check(guarded and auto==limited_profile(t,both=experiment!="core") and switching==(experiment=="switch"),
              "restricted profile scope")
    else:
        check(not auto or guarded and auto==generated_profile(t),"generated profile scope")
    settings = dict(PORT=3, BLOCKS={"TrueHD":original, "TrueHD+dts":trial}, AUTO=auto,
                    TARGET=auto["links"][2] if auto else t.plan.hashes[1],
                    GUARDED=guarded, REF={"profile":{"db":t.base["db"]}})
    head += "".join("\n%s=%r"%(key,val) for key,val in settings.items())+"\n"
    if guarded:
        from resident_model import support
        head += support()+"\n"
    if experiment:
        head += active_extension(t,experiment)
        # Scope the existing diagnostic-history check to this session only.
        # The first retained record must still predate the start of the test.
        marker=head.index('    return [s.split("earc_route: "',head.index("def audit_log("))
        stop=head.index("def diagnostic_result(",marker)
        head=head[:marker]+"    return session_lines(rawlog)\n\n"+head[stop:]
        head+=source("renew_audit_tv.py")+"\n"
    update = source("advert_window_tv.py")
    if not auto:
        head += update[update.index("def service_update("):update.index("def dynamic_target(")]
    if switching:
        check(auto and guarded,"switch requires a verified generated profile")
        head += "\nARC_SWITCH=True\nVLC_MANUAL=True\n"+source("arc_switch_tv.py")+"\n"
    head += source("arc_session_tv.py")+"\n"
    check((not auto or head.count('"updateEdid"')==int(bool(experiment))) and
          head.count("service_update(3,")==2 and head.count("setConfigs")==int(guarded) and
          head.count("setSystemSettings")==int(experiment in ("auto","speaker")) and
          head.count("driver.enter(")==1 and all(i not in head for i in (
            "service_update(1,", "restart", "apply_audio(",
            "set-default-sink","insmod","cset","amixer","/dev/snd","/proc/aaudio")),
            "trial scope")
    code = head+"arc_run("+driver+")\n"
    compile(code,"<ARC session>","exec")
    return code.encode("ascii")


def validate_diagnostic(t,tag):
    r = json.loads((DIR/(tag+".json")).read_text())
    tv = r["tv"]
    ev = tv["driver"]
    check(not r["errors"] and not tv["errors"] and ev["removed"] and ev["ram_clear"] and
          ev["audit"]["output3"]==[3,0,2,48000,0] and ev["audit"]["clock_hz"]==48000 and
          ev["flags"]==ev["flags_after"] and tv["after"]["begin"]>t.last, "missing ARC diagnostic")
    verify_return(t,tv["after"],r["fed_after"])
    return tv["after"]["end"]


def accepted_stream(trial,r):
    tv = r["tv"]
    check(not tv["errors"] and tv.get("lease")==0 and r["exit"]==0 and
          not r["stderr"], "trial interrupted")
    frames = tv["frames"]
    trial.observe(tv["last"], tv["stats"], frames, tv["log"], tv["read_at"])
    target = r["fed_trial"]["digest"]
    slot = arc_signal(tv["last"]["sample"],3,"DTS",trial.owner,target)
    event = arc_event(tv["log"],trial.started,tv["last"]["end"],"DTS",slot)
    # The pass-through driver overrides LG's PCM request. Codec_type retains
    # that request (1), whereas stock AC-3 requests 2. Require the hardware
    # format transition alongside the accepted event and ARC status callback.
    changes=[]
    for line in tv["log"]:
        m=re.match(r"^\[\s*(\d+)\.(\d{6})\].*audio_hal_earc_set_output_format\s+\d+: "
                   r"eARC Output Format : (\d+), (\d+)",line)
        if m and trial.started < int(m[1])*1000000+int(m[2]) <= tv["last"]["end"]:
            changes.append((int(m[1])*1000000+int(m[2]),m[3],m[4]))
    check(changes and 0<=event-changes[-1][0]<100000 and changes[-1][1:]==("1","48000"),
          "missing encoded output transition")
    tail = [f for f in frames if f["begin"]>=event]+[tv["last"]["sample"]]
    acquisition={}
    if r.get("experiment"):
        from arc_limit import acquisition_tail
        tail,acquisition=acquisition_tail(tail,slot,event,trial.owner,target)
    check(len(tail)>=9 and tail[-1]["end"]-tail[0]["begin"]>=1600000 and
          0<=tail[0]["begin"]-event<550000 and all(0<=v["begin"]-u["end"]<750000
              for u,v in zip(tail,tail[1:])),"output observation gap")
    check(all(arc_signal(f,3,"DTS",trial.owner,target)==slot and
              f["outputs"][2][3]=="Pass-Through" for f in tail) and
          len({tuple(f["outputs"][2]) for f in tail})==1 and
          len({int(f["arc_fields"]["Underflow"]) for f in tail})==1,
          "output or FIFO not stable")
    fedora_result(r["fed"],"DTS",target,audible=r.get("audible",False),
                  channels=r.get("channels",False))
    return dict(event_us=event,steady_samples=len(tail),
                steady_us=tail[-1]["end"]-tail[0]["begin"],slot=slot,**acquisition)


def verify_cleanup(trial,r):
    tv = r["tv"]
    verify_return(trial,tv["after"],r["fed_after"])
    check(all(y>x>0 for x,y in (r["nhk_before"],r["nhk_after"])),"NHK paused")
    if "cleanup" in tv:
        guard = tv["cleanup"]
        if r.get("experiment"):
            check(guard.get("restore_ports",[]) in ([],[1],[3],[3,1]) and
                  guard["requests"]==len(guard.get("restore_ports",[])) and
                  not guard.get("restore_errors"),"unexpected input restoration")
        check(guard.get("requested") and guard.get("restored") and
              guard["requests"]<=(2 if r.get("experiment") else 1),
              "restoration unverified")
    if "driver" in tv:
        ev = tv["driver"]
        check(ev["removed"] and ev["ram_clear"] and ev["flags"]==ev["flags_after"],"driver cleanup")
        if ev.get("ready") or ev.get("active"):
            check(ev.get("requested") and ev.get("unloaded") and ev.get("restored") and
                  tv.get("owner")==trial.owner and ev.get("held_pcm"),"driver return unverified")
    if r.get("fed"):
        fed=r["fed"]
        check(fed["exit"]==0 and fed["events"][-1][0]=="done" and
              fed["events"][-1][1][2:4]==[[4,130,0,2],"closed"], "source cleanup")
    r["restored"]=True


def resume_nhk():
    from mat_activity import status
    time.sleep(1.2)
    s=status()
    if s["app"]=="NHK" and s["started"]==0:
        subprocess.run(["adb","-s","192.0.2.227:5555","shell","input","keyevent",
                        "KEYCODE_MEDIA_PLAY"],check=True,timeout=6)
        time.sleep(2)
    for attempt in range(3):
        try:
            return nhk_frames()
        except ValueError:
            if attempt==2:
                raise
            time.sleep(1)


def run(pipe,pin,tag,*,guarded=False,generated=False,diagnostic_tag="audit03",audible=False,
        switching=False,channels=False,experiment=None,reference=None):
    check(not guarded or generated,"manual profile superseded on this ARC route")
    check(not switching or guarded and generated and not audible,"silent input switch only")
    check(not channels or audible,"channel cues require audible playback")
    t = controls() if reference is None else reference
    dest = path_for(tag)
    diag_at = validate_diagnostic(t,diagnostic_tag)
    auto = generated_profile(t) if generated else None
    if experiment:
        from arc_limit import limited_profile, inputs, check_sources
        check(guarded and generated and not audible and not channels,"silent restricted ARC only")
        auto=limited_profile(t,both=experiment!="core")
    if audible:
        from arc_sync import SYNC_PIN,clocked_source,screen_result
        check(guarded and generated,"use verified ARC profile")
        source=clocked_source(t.plan,audible=True,channels=channels)
        source_pin=SYNC_PIN
        if channels:
            from arc_channels import CHANNEL_PIN
            source_pin=CHANNEL_PIN
    else:
        source = source_program("DTS",t.plan,generated=generated and not experiment)
        source_pin=CARRIERS["DTS"]
        if switching or experiment:
            from arc_return import with_clock
            source=with_clock(source)
    program = trial_program(t,guarded,auto,switching=switching,experiment=experiment)
    if experiment:
        from rust_host import assemble
        program = assemble(program,experiment)
    r = dict(utc=stamp(),guarded=guarded,generated=generated,audible=audible,channels=channels,
             switching=switching,errors=[],restored=False,confirmed=False,stages={},
             nhk_before=nhk_frames(), program=digest(program))
    rx = receiver()
    check(yamaha_probe(t.base,t.plan,rx), "different Yamaha path")
    r["receiver"]=rx.hex()
    r["fed_before"]=inputs() if experiment else observe()
    if experiment:
        r["experiment"]=experiment
        check_sources(t,r["fed_before"],False)
    cmd = ssh(pipe,pin)
    cmd[-1] = "python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read(%d))'" % len(program)
    tv = subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    messages = queue.Queue()
    def drain():
        try:
            for line in tv.stdout:
                messages.put(json.loads(line))
        finally:
            messages.put(None)
    threading.Thread(target=drain,daemon=True).start()
    peer = None
    def stop_peer():
        nonlocal peer
        if peer is not None:
            current,peer=peer,None
            r["fed"]=current.close()
    def note(e):
        r["errors"].append(type(e).__name__+" "+str(e)[:140])
    try:
        tv.stdin.write(program)
        tv.stdin.flush()
        deadline = time.monotonic()+98
        while True:
            msg = messages.get(timeout=max(.1,deadline-time.monotonic()))
            check(msg is not None,"session stopped")
            k,now,data = msg
            if k=="done":
                r["tv"]=data
                break
            if k=="stop":
                stop_peer()
                continue
            if k in ("transition","resume") and experiment in ("auto","speaker"):
                check("settled" in r["stages"] and "resuming" not in r,"unexpected menu change")
                if peer is not None and peer.proc.poll() is None:
                    try:
                        peer.send(b"K")
                    except BrokenPipeError:
                        stop_peer()
                elif peer is not None:
                    stop_peer()
                if k=="transition":
                    continue
                r["resuming"]=now
                r["resume_sources"]=inputs()
                check_sources(t,r["resume_sources"],True)
                if peer is not None and peer.proc.poll() is not None:
                    stop_peer()
                if peer is None:
                    r["fed_first"]=r.pop("fed")
                    check(r["fed_first"]["events"][-1][0]=="done" and
                          r["fed_first"]["events"][-1][1][2:4]==[[4,130,0,2],"closed"],
                          "previous player did not release HDMI")
                    peer=Peer("DTS",source)
                    kind,v=peer.q.get(timeout=3)
                    check(kind=="ready" and v[0]=="DTS" and v[3:]==[[6,130,0,2],
                          r["resume_sources"]["digest"],source_pin],"unsafe recovery source")
                peer.send(b"K")
                tv.stdin.write(b"K")
                tv.stdin.flush()
                continue
            if k=="read1" and experiment=="switch":
                from live_core import safe_input
                check("onn_away" not in r,"duplicate Onn check")
                r["onn_away"]=[now,safe_input()]
                continue
            if k=="running":
                check(peer and peer.proc.poll() is None,"lost source")
                peer.send(b"K")
                continue
            check(k not in r["stages"],"repeated operation")
            r["stages"][k]=[now,data]
            if k=="baseline":
                check(data["begin"]>diag_at,"boot or timestamp changed")
                t.prepare(data,r["fed_before"],now,probe_rx=rx)
            elif k=="policy":
                factory=None
                if guarded:
                    reference=json.loads((HERE/"build/advertise/model1.json").read_text())
                    factory=reference["samples"][-1]["db"]["configd_factory_db.json"]
                check(t.announcement(data,now,factory)==(3,{"earc_audio":"290957071507503d04c0",
                      "hpd_reset":True}),"wrong announcement")
            elif k=="advertised":
                r["fed_trial"]=observe()
                check(receiver()==rx,"receiver path changed")
                t.arm(data,r["fed_trial"],now)
            elif k=="waiting" and auto:
                t.waiting(data[0],data[1],now)
            elif k==("settled" if auto else "opened"):
                if auto:
                    r["fed_trial"]=inputs() if experiment else observe()
                    if experiment:
                        check_sources(t,r["fed_trial"],True)
                    check(receiver()==rx,"receiver path changed")
                    t.generated_ready(data[0],data[1],now,auto,r["fed_trial"])
                else:
                    t.opened(data[0],data[1],now)
                peer=Peer("DTS",source)
                kind,v=peer.q.get(timeout=5)
                check(kind=="ready" and v[0]=="DTS" and v[3:]==[[6,130,0,2],
                      r["fed_trial"]["digest"],source_pin],"source not ready")
                peer.send(b"K")
                print("DTS channel cues" if channels else "DTS sync cues" if audible else "Silent DTS core",flush=True)
            else:
                raise ValueError("unknown step")
            tv.stdin.write(b"K")
            tv.stdin.flush()
    except Exception as e:
        note(e)
    finally:
        try:
            tv.stdin.close()
        except OSError:
            pass
        try:
            stop_peer()
            r["exit"]=tv.wait(timeout=124)
            r["stderr"]=tv.stderr.read().decode("ascii","replace")[-400:]
            while not messages.empty():
                msg=messages.get()
                if msg and msg[0]=="done":
                    r["tv"]=msg[2]
            r["fed_after"]=inputs() if experiment else observe()
            try:
                r["nhk_after"]=resume_nhk()
                verify_cleanup(t,r)
                if experiment:
                    check_sources(t,r["fed_after"],False)
            except Exception as e:
                note(e)
            r["output"]=accepted_stream(t,r)
            if switching:
                from arc_return import verify_switch
                r["recovery"]=verify_switch(t,r)
            if experiment:
                from arc_limit import verify_limited
                r["restricted"]=verify_limited(t,r)
            if experiment:
                trace=r["tv"]["rust"]
                check(trace.get("exit")==0 and trace["events"][-1][2]["action"]=="release"
                      and [a["codec"] for _,_,a in trace["events"] if a["action"]=="verified"]==
                      (["DTS","PCM","DTS"] if switching else ["DTS"] if experiment=="core" else ["DTS","DTS"]),
                      "incomplete Rust supervisor run")
            r["confirmed"]=True
            if audible:
                r["flash_ms"]=screen_result(r["fed"],channels=channels)
        except Exception as e:
            note(e)
        finally:
            with dest.open("x") as f:
                json.dump(r,f,indent=2)
    return r


def repeat_direct(pipe,pin,tag):
    """One stock PCM warm-up and one silent core stream. No whole-track loop.

    Uses the previously approved temporary factory model change. As in the
    original trial, keep power applied until both configuration hashes match.
    """
    path_for(tag)
    path_for(tag+"-pcm")
    t=controls()
    validate_diagnostic(t,"audit03")
    check(yamaha_probe(t.base,t.plan,receiver()),"unexpected receiver")
    warm=run_stock(pipe,pin,tag+"-pcm","PCM")
    check(check_control(warm)==t.plan and stable_stock(t.base,warm["tv"]["after"]),
          "warm-up altered the baseline")
    verify_return(t,warm["tv"]["after"],warm["fed_after"])
    print("Stock PCM and NHK verified",flush=True)
    return run(pipe,pin,tag,guarded=True,generated=True)
