"""C5 stock PCM to AC-3 to PCM trial. All TV state is in memory.
The PC assembles this with the tested read-only PCM helpers. Only the
explicitly armed program includes the previously verified mixer request.
"""
import select
import signal
import sys
if "snapshot" not in globals():
    from pcm_observe import (CLOCK, AUDIO, DSP, PCM, KEYS, fields, require, preview,
                             lines, route, cget, snapshot, json, os, time, re)
    from pcm_window import FIELDS, observed

AC3 = [2, 2, 0, 0, 0]
WINDOW = 7350000
COLUMNS = ("at_us","input","hz","adec","started","channels","earc","route",
           "cache","controller","underflow","link","es_in","dsp_codec","mode","mixer","cost_us")


def value(group, key):
    matches = [x.partition("=")[2] for x in group if x.startswith(key+"=")]
    return matches[0] if len(matches)==1 else "?"


def integer(group, key):
    s = value(group, key).replace("(int)","")
    return int(s) if s.isdigit() else -1


def linked(base):
    edges = [re.sub(r"_[0-9a-f]{16}(?=_(?:in|out))","",s.strip()).rstrip(";")
             for s in lines(DSP+"dot_module_connection") if " -> output_arc_" in s]
    return edges == [base["controller"]+"_out0 -> "+base["output"]+"_in0"]


def reading(base, beginning, slow):
    # The controller is read separately from the mixer cache, including
    # during NO_AUDIO. Missing fields are never converted into mute.
    start = CLOCK()
    ctl = DSP+"processors/dsp1/outctrlbin/"+base["controller"].split("_")[-1]+"/prop"
    hd = DSP+"processors/dsp0/hdmi1/"+base["source"].split("_")[-1]+"/"
    muted = {"(bool)true":1,"(bool)false":0}.get(value(lines(ctl),"mute-output"),-1)
    stamp = CLOCK()
    h, a, s = (lines(AUDIO+k) for k in ("hdmi","adec.p1","sndout"))
    arc = s[s.index("[ARC]")+1:s.index("[EARC]")]
    earc = s[s.index("[EARC]")+1:s.index("[BLUETOOTH]")]
    fmt = [integer(earc,k) for k in KEYS]
    kind = value(h,"Codec")
    link = count = codec = mode = bit = None
    if slow:
        link = int(linked(base))
        info = lines(hd+"prop")
        codec, mode = integer(info,"codec"), integer(info,"mode")
        es = re.search(r"ES\s+in/out byte\s*:\s*(\d+)/", "\n".join(lines(hd+"lstatus")))
        count = int(es.group(1)) if es else -1
        bit = cget(81)[5]
        if cget(92) != fmt:
            fmt = []  # a format edge crossed the two samples
    if value(h,"HDMIConnected")!="1" or value(a,"Connect")!="HDMI_PORT3":
        link = 0
    return [stamp-beginning,kind,integer(h,"SamplingRate"),value(a,"CurCodec"),
            integer(a,"Start"),integer(a,"SrcChannel"),value(earc,"EArcOnOff"),fmt,
            integer(arc,"Mute"),muted,integer(earc,"Underflow"),link,count,codec,mode,bit,CLOCK()-start]


def signal_loss(row, expected):
    if isinstance(row,dict):
        return "missing observation"
    if row[9] != expected:
        return "controller release" if row[9] == 0 else "unknown controller"
    if row[8] != expected or row[15] not in (None,expected):
        return "driver mute changed"
    if row[6] != "On" or row[11] == 0:
        return "link changed"


def child(base, start, fd):
    due = start
    i = 0
    while CLOCK()-start < WINDOW-65000:
        try:
            row = reading(base, start, i%5==0)
        except Exception as exc:
            row = dict(at_us=CLOCK()-start, error=type(exc).__name__)
        os.write(fd, (json.dumps(row, separators=(",",":"))+"\n").encode("ascii"))
        i += 1
        due += 25000
        due = max(due, CLOCK()+1000)
        time.sleep(max(0,due-CLOCK())/1e6)


def emit(message):
    try:
        print(message, flush=True)
    except (BrokenPipeError,OSError):
        pass


def observe(base, bit, result):
    rd, wr = os.pipe()
    start = CLOCK()
    try:
        pid = os.fork()
    except BaseException:
        os.close(rd)
        os.close(wr)
        raise
    if not pid:
        try:
            os.close(rd)
            child(base,start,wr)
        finally:
            os._exit(0)
    os.close(wr)
    buf = b""
    deadline = start+WINDOW
    done = False
    try:
        while CLOCK() < deadline:
            left = max(0, deadline-CLOCK())/1e6
            if not select.select([rd],[],[],min(.05,left))[0]:
                if CLOCK()-start>250000 and not result["rows"]:
                    result["loss"]="observer unavailable"
                    emit("STOP")
                continue
            data = os.read(rd,4096)
            if not data:
                done = True
                break
            buf += data
            while b"\n" in buf:
                line,buf = buf.split(b"\n",1)
                row = json.loads(line)
                result["rows"].append(row)
                trouble = signal_loss(row, bit)
                if trouble and not result.get("loss"):
                    result["loss"] = trouble
                    emit("STOP")
                # The source can start only after three post-mute reads.
                if len(result["rows"])==3 and not result.get("loss"):
                    require(CLOCK()-start < 220000, "late observer")
                    result["trigger_us"] = CLOCK()-start
                    emit("HELD" if bit else "PREVIEW")
    finally:
        os.close(rd)
        os.waitpid(pid,os.WNOHANG)
        result["watch_us"] = CLOCK()-start
        if not done or buf or result["watch_us"] < WINDOW-150000:
            result["watch_incomplete"] = True
            emit("STOP")


def owner_check(base):
    # Fresh route check, no DSP property reads. An input format switch
    # may recreate an intermediate buffer. Require the same endpoints
    # and two matching full PCM graphs within each check.
    t = CLOCK()
    a = route()
    require(all(a[k]==base[k] for k in FIELDS if k!="graph"), "endpoint change")
    require(cget(91)==[1] and cget(92)==PCM, "eARC route changed")
    mix = cget(81)
    require(mix[:5]+mix[6:]==base["mixer"][:5]+base["mixer"][6:], "other mute changed")
    require(route()==a and linked(base) and CLOCK()-t<120000, "owner unstable")
    return (a["graph"],mix[5])


def matches(base, row, bit):
    return (all(row[k]==base[k] for k in FIELDS if k!="graph") and
            row["pcm"]==base["pcm"] and observed(row)==(bit,bit,bit) and
            row["mixer"][:5]+row["mixer"][6:]==base["mixer"][:5]+base["mixer"][6:])


def recover(base, report, began, setter):
    last = "PCM unavailable"
    while CLOCK()-began < 11200000:
        try:
            ident = owner_check(base)
            time.sleep(.085)
            require(owner_check(base)==ident, "different recovery reads")
            break
        except Exception as exc:
            last = str(exc)
            time.sleep(.12)
    else:
        raise ValueError("no matching PCM recovery route: "+last)
    require(CLOCK()-began < 11700000, "expired recovery")
    report["restore_precondition"] = ident
    if ident[1] == 1:
        require(setter is not None and report["attempted"]==[1], "no mute owned")
        report["attempted"].append(0)
        setter(0)
    report["restore_us"] = CLOCK()-began
    for gap in (.07,.24):
        time.sleep(gap)
        row = snapshot()
        report["after"].append(row)
        require(matches(base,row,0) and row["graph"]==ident[0], "PCM readback mismatch")
    require(report["after"][0]["underflow"] == report["after"][1]["underflow"],
            "underflow still changing")
    report["baseline_back"] = True


def run_transition(setter=None):
    report=dict(attempted=[], rows=[], columns=COLUMNS, after=[], errors=[], baseline_back=False)
    try:
        base = preview()["samples"][-1]
        report["base"] = base
        require(base["duration_us"]<120000 and owner_check(base)==(base["graph"],0), "preflight")
    except Exception as exc:
        report["errors"].append("declined "+str(exc))
        return report
    began = CLOCK()
    bit = int(setter is not None)
    try:
        if bit:
            report["attempted"].append(1)
            setter(1)
        for gap in (.04,.06):
            time.sleep(gap)
            row = snapshot()
            require(matches(base,row,bit) and row["graph"]==base["graph"] and
                    row["underflow"]==base["underflow"], "initial hold")
        require(CLOCK()-began<550000,"slow initial hold")
        report["hold_us"] = CLOCK()-began
        observe(base,bit,report)
    except BaseException as exc:
        report["errors"].append("hold "+str(exc))
        emit("STOP")
    finally:
        try:
            recover(base,report,began,setter)
        except BaseException as exc:
            report["errors"].append("restore "+str(exc))
    return report


def trial_main(setter=None):
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    emit("BEGIN")
    report = run_transition(setter)
    emit("RESULT "+json.dumps(report,separators=(",",":")))
