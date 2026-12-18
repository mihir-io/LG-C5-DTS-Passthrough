"""Private, bounded ARC tests on the two direct inputs, no Android preference changes."""
import json
import queue
import re
import subprocess
import threading
import time

from advert_fedora import CALL, READ
from advert_read import source, ssh, stamp
from arc_edid import layout, digest, propose, descriptors, coding
from arc_guard import arc_link, arc_signal
from arc_live import controls, generated_profile, path_for, receiver, verify_return, resume_nhk
from arc_stock import nhk_frames, tv_library
from arc_supervisor import dynamic_control, yamaha_probe
from core_peer import shell
from firmware import check

NORMAL="26095707150750"
CORE="290957071507503d04c0"
WIDE="2c0957071507503d1ec05f7e07"


def plans(t):
    result={}
    for p in (1,3):
        port=bytes.fromhex(t.base["ports"][p-1])
        plan=propose(p,port,port)
        check(layout(port).audio.hex()==NORMAL and layout(plan.trial).audio.hex()==CORE and
              not layout(port).speaker and dynamic_control(t.base,plan),"wrong ARC input")
        result[p]=plan
    check(result[3]==t.plan,"unexpected HDMI 3")
    return result


def settings(t):
    auto=generated_profile(t)
    orig=[digest(bytes.fromhex(s)) for s in t.base["ports"]]
    wide=list(auto["links"])
    wide[0]=auto["hdmi1"]
    limited=list(orig)
    for p,plan in plans(t).items():
        limited[p-1]=plan.hashes[1]
    return dict(LINKS=orig,WIDE_LINKS=wide,CORE_LINKS=limited,
                NORMAL_AUDIO=NORMAL,CORE_AUDIO=CORE,WIDE_AUDIO=WIDE,
                BASELINE={k:t.base[k] for k in ("db","state","controls","info","menu","services","cache")})


def extension(t,probe=False):
    text=source("arc_limit_tv.py")
    if not probe:
        text=text[:text.index("def probe_cleanup(")]
    return "".join("\n%s=%r"%(k,v) for k,v in settings(t).items())+"\n"+text+"\n"


def limited_profile(t, *, both=False):
    target=generated_profile(t)
    restricted=settings(t)["CORE_LINKS"]
    for i in (0,2):
        target["links"][i]=restricted[i]
    target["hdmi1"]=restricted[0]
    if both:
        row,=[r for r in target["controls"]["data"] if r["inputPort"]==1]
        row["sads"]=WIDE
    return target


TRIPS={"auto":("soundOutputDigital","passThrough","auto"),
       "speaker":("soundOutput","external_arc","tv_speaker")}


def setting_extension(experiment):
    extra=source("setting_read.py").split("def choices(")[1].split("def sound_snapshot(")[0]
    return ("\nVLC_MANUAL=True\nLG3='com.webos.app.hdmi3'\nMENU_TRIP=%r\n"%(TRIPS[experiment],)
            +"def choices("+extra+source("option_trip_tv.py").split("def option_set(")[0]
            +source("arc_bound_menu_tv.py")+"\n")


def active_extension(t,experiment):
    check(experiment in ("core","switch","auto","speaker"),"unrecognized ARC test")
    text=extension(t)+"\nLIMIT_TEST=%r\nUNRESTRICTED=%r\n"%(experiment,generated_profile(t))
    text+="\nPRIME_INPUTS=%r\n"%(experiment!="core")
    text+=source("arc_bound_tv.py")+"\n"
    if experiment in ("auto","speaker"):
        text+=setting_extension(experiment)
    return text


def acquisition_tail(frames,slot,event,owner,target):
    # A format callback can arrive before LG clears the decoder's initial
    # mute. Only classify the first observation, never a later dropout.
    from arc_guard import arc_path_check
    check(len(frames)>=10,"missing onset samples")
    first=frames[0]
    d=first["decoders"][slot]
    delay=first["begin"]-event
    muted=d[2]=="1"
    if muted:
        arc_path_check(first["outputs"])
        check(0<=delay<=100000 and first["hdmi"][:4]==["1","1","DTS","48000"] and
              all(int(v)>0 for v in first["hdmi"][4:6]) and first["owner"]==owner and
              first["edid"]==target and first["arc_on"]=="1" and d[0:3]==["HDMI_PORT1","1","1"]
              and d[5]=="1" and d[3] in ("UNKNOWN","DTS") and
              sum(x[1]=="1" for x in first["decoders"])==1 and
              first["outputs"][2]==frames[1]["outputs"][2] and
              first["arc_fields"]["Underflow"]==frames[1]["arc_fields"]["Underflow"] and
              first["end"]<=frames[1]["begin"]<=event+350000,"unresolved startup mute")
    check(len({f["decoders"][slot][4] for f in frames})==1,"source channel count changed")
    tail=frames[int(muted):]
    arc_signal(tail[0],3,"DTS",owner,target)
    return tail,dict(first_muted_us=delay if muted else None,
                     first_unmuted_us=tail[0]["begin"]-event,source_channels=d[4])


def verify_limited(t,r):
    from arc_return import source_continuity
    tv=r["tv"]
    check(r["restored"] and not r["errors"] and tv["cleanup"]["restored"] and
          not tv["cleanup"].get("restore_errors"),"incomplete limited session")
    check_sources(t,r["fed_before"],False)
    check_sources(t,r["fed_trial"],True)
    check_sources(t,r["fed_after"],False)
    expected=limited_profile(t,both=bool(tv.get("published")))
    if tv.get("published"):
        p=tv["published"]
        arc_link(p,1,t.owner,regenerated=True)
        check(p["db"]==t.db and p["controls"]==expected["controls"] and
              [digest(bytes.fromhex(b)) for b in p["ports"]]==settings(t)["WIDE_LINKS"] and
              tv["before_limits"]["end"]<p["begin"]<p["end"]<tv["applied"][0][1],
              "wrong input initialization")
    check([v[0] for v in tv["applied"]]==[3,1] and tv["before_limits"]["end"]<
          tv["applied"][0][1]<tv["applied"][1][1]<tv["regenerated"]["begin"],"limit chronology")
    for name in ("regenerated","active","last"):
        s=tv[name]
        arc_link(s,3,t.owner,regenerated=True)
        check([digest(bytes.fromhex(p)) for p in s["ports"]]==expected["links"] and
              s["db"]==t.db and all(s[k]==expected[k] for k in
              ("state","info","menu","controls","services","cache")),"limit changed")
    outcome=dict(fedora=CORE,onn=CORE)
    if r["experiment"] in ("auto","speaker"):
        from arc_setting import verify_setting
        outcome["settings"]=verify_setting(t,r)
    else:
        span=r["output"]["steady_us"]/1e6
        if r["switching"]:
            span=(tv["back"]["last"]["end"]-tv["last"]["end"])/1e6
            at,link=r["onn_away"]
            check(tv["away"]["request"]<at<tv["away"]["last"]["begin"] and link==expected["hdmi1"],
                  "Onn readback on HDMI 1")
            for leg in (tv,tv["away"],tv["back"]):
                check(all(f["input1"]==link for f in leg["frames"]+leg.get("transition",[])),
                      "HDMI 1 republished during input change")
        outcome["clock"]=source_continuity(r["fed"]["events"],span)
    return outcome


def trial(pipe,pin,tag,experiment):
    from arc_live import run, validate_diagnostic
    t=controls("bounded-pcm","bounded-dd")
    validate_diagnostic(t,"bounded-audit")
    check_sources(t,inputs(),False)
    return run(pipe,pin,tag,guarded=True,generated=True,switching=experiment=="switch",
               reference=t,experiment=experiment,diagnostic_tag="bounded-audit")


def probe_program(t):
    code=tv_library(False)+extension(t,True)+"\nlimit_probe()\n"
    check(code.count('"updateEdid"')==1 and all(k not in code for k in
          ("setConfigs","setSystemSettings","restart","insmod","cset",'\"launch\"')),"unexpected scope")
    compile(code,"<ARC format check>","exec")
    return code.encode("ascii")


def inputs():
    # Receiver and TV are both named LG on this topology. Read only ATI HDMI ELD.
    import base64
    read=READ.split("for p in")[0]+r'''for p in /proc/asound/card*/eld#0.0; do
 c=$(basename "$(dirname "$p")"); n=${c#card}
 grep -qE "^[[:space:]]*$n[[:space:]]+.*HDA-Intel - HDA ATI HDMI" /proc/asound/cards || continue
 grep -E '^(monitor_name|eld_valid|sad_count|sad[0-9]+_coding_type|sad[0-9]+_channels|sad[0-9]+_rates)' "$p"
done'''
    row=subprocess.check_output(CALL+[read],timeout=7).decode().splitlines()
    raw=base64.b64decode(row[0],validate=True)
    layout(raw)
    onn=bytes.fromhex(shell("cat /sys/class/amhdmitx/amhdmitx0/rawedid"))
    layout(onn)
    return dict(utc=stamp(),edid=raw.hex(),digest=digest(raw),eld=row[1:],onn=onn.hex(),
                onn_digest=digest(onn))


def check_sources(t,observed,active):
    codes=[1,2,7] if active else [1,2]
    for p,plan in plans(t).items():
        raw=bytes.fromhex(observed["edid" if p==3 else "onn"])
        check(raw==(plan.trial if active else plan.stock) and
              [coding(v) for v in descriptors(layout(raw).audio)]==codes and
              digest(raw)==observed["digest" if p==3 else "onn_digest"],"wrong source HDMI "+str(p))
    text="\n".join(observed["eld"])
    check(re.findall(r"(?m)^monitor_name\s+(.+)$",text)==["LG TV SSCR2"] and
          re.findall(r"(?m)^eld_valid\s+(\d+)",text)==["1"] and
          re.findall(r"(?m)^sad_count\s+(\d+)",text)==[str(len(codes))] and
          [int(v,16) for v in re.findall(r"(?m)^sad\d+_coding_type\s+\[0x([0-9a-fA-F]+)\]",text)]==codes,
          "Fedora did not adopt HDMI audio formats")
    if active:
        check(re.search(r"(?m)^sad2_channels\s+6$",text) and
              re.search(r"(?m)^sad2_rates\s+\[0x[0-9a-fA-F]+\]\s+48000$",text),"unexpected DTS ELD")


def verify_probe(t,r):
    check(not r["errors"] and r["exit"]==0 and not r["stderr"],"probe failure")
    s=settings(t)
    check_sources(t,r["before"],False)
    check_sources(t,r["during"],True)
    check_sources(t,r["after"],False)
    v=r["result"]
    c=r["cleanup"]
    check(v.get("applied")==[3,1] and not v.get("error") and v["guard"]==0 and c["requested"] and
          not c.get("restore_errors") and c["restore_ports"]==[3,1],"probe incomplete")
    verify_return(t,v["base"],r["before"])
    verify_return(t,c["after"],r["after"])
    check(v["base"]["end"]<r["active"]["begin"]<r["active"]["end"]<
          v["last"]["begin"]<v["last"]["end"]<c["after"]["begin"] and
          r["nhk_after"][1]>r["nhk_after"][0]>r["nhk_before"][1],"missing chronology")
    for snap in (r["active"],v["last"]):
        arc_link(snap,1)
        check(snap["model"]=="TrueHD" and all(snap[k]==v for k,v in s["BASELINE"].items()) and
              [digest(bytes.fromhex(raw)) for raw in snap["ports"]]==s["CORE_LINKS"],"unrelated change")
        arc_signal(snap["sample"],1,"PCM",0,s["CORE_LINKS"][0])
    return True


def probe(pipe,pin,tag):
    t=controls()
    dest=path_for(tag)
    code=probe_program(t)
    r=dict(utc=stamp(),before=inputs(),errors=[],nhk_before=nhk_frames())
    check_sources(t,r["before"],False)
    check(yamaha_probe(t.base,t.plan,receiver()),"receiver mismatch")
    cmd=ssh(pipe,pin)
    cmd[-1]="python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read(%d))'"%len(code)
    proc=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    lines=queue.Queue()
    def read():
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)
    threading.Thread(target=read,daemon=True).start()
    try:
        proc.stdin.write(code)
        proc.stdin.flush()
        while True:
            line=lines.get(timeout=52)
            if not line:break
            k,data=json.loads(line)
            check(k in ("active","cleanup","result") and k not in r,"bad response")
            r[k]=data
            if k=="active":
                try:
                    r["during"]=inputs()
                finally:
                    proc.stdin.write(b"K")
                    proc.stdin.flush()
    except Exception as exc:
        r["errors"].append(str(exc)[:130])
    finally:
        try:
            proc.stdin.close()
            r["exit"]=proc.wait(timeout=55)
            r["stderr"]=proc.stderr.read().decode("ascii","replace")[-400:]
            r["nhk_after"]=resume_nhk()
            r["after"]=inputs()
            r["verified"]=verify_probe(t,r)
        except Exception as exc:
            r["errors"].append(str(exc)[:140])
        finally:
            with dest.open("x") as f:json.dump(r,f,indent=2)
    return r
