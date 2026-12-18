"""Isolated ARC session code. Functions run on the C5 via the local controller."""
# The pinned package checks PCM before and after its diagnostic and on removal.
# In this experiment the independent ARC section is authoritative.
def snapshot():
    f = arc_frame(1)
    return dict(frame=f, underflow=int(f["arc_fields"]["Underflow"]))


def identity(s):
    f = s["frame"]
    return [f["hdmi"][:4], f["decoders"], f["outputs"][1:], f["arc_on"]]


def observed(s):
    return int(s["frame"]["outputs"][2][2])


def pcm_ok(s):
    f = s["frame"]
    target = LINKS[0]
    if globals().get("AUTO") and f["owner"] and f["edid"]==AUTO["hdmi1"]:
        target = AUTO["hdmi1"]
    if globals().get("LIMIT_TEST") and f["owner"] and f["edid"]==WIDE_LINKS[0]:
        # LG can republish its own HDMI 1 block during the return to PCM.
        target = WIDE_LINKS[0]
    arc_signal(f, 1, "PCM", f["owner"], target)
    return f["outputs"][2][3:] == ["PCM","1","2"]


def checked_snapshot(port, owner, links, model, db):
    s = arc_snapshot()
    generated = bool(globals().get("AUTO") and port==3)
    arc_link(s, port, owner, regenerated=generated)
    reference = AUTO if generated else BASELINE
    require(s["end"]-s["begin"] < 4000000 and all(s[k]==reference[k] for k in
            ("menu","controls","services","cache","state","info")), "ARC configuration changed")
    require(s["db"]==db and s["model"]==model and
            [hashlib.sha256(bytes.fromhex(v)).hexdigest() for v in s["ports"]]==links,
            "profile mismatch")
    if port == 1:
        arc_signal(s["sample"],1,"PCM",owner,LINKS[0])
    return s


def arc_preflight():
    for sig in (signal.SIGHUP,signal.SIGPIPE,signal.SIGINT,signal.SIGTERM):
        signal.signal(sig,signal.SIG_IGN)
    system_check()
    require(audio_absent() and not any(n.startswith("c5-core-") for n in os.listdir("/tmp")),
            "prior session")
    require(any(row.split()[1:3] == ["/tmp","tmpfs"] for row in lines("/proc/mounts")),
            "no temporary RAM filesystem")
    return checked_snapshot(1,0,LINKS,ORIGINAL,BASELINE["db"])


def arc_diagnostic(driver):
    r = dict(errors=[],hold=[])
    try:
        arc_preflight()
        r["base"] = driver.prepare(r)
    except Exception as e:
        r["errors"].append(type(e).__name__+" "+str(e)[:115])
        r["diagnostic"] = [x.partition(" source=")[0][:140] for x in audit_log()[-32:] if x.startswith((
            "initial eARC nonpcm=","clock3 ready=","output3 type=","audit complete;"))]
    finally:
        if driver.folder:
            driver.finish(r)
    r["after"] = arc_snapshot()
    return r
