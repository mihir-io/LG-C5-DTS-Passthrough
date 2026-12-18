"""Read-only timer calibration on the stopped source, never a trial baseline."""
if "window" not in globals():
    from pcm_window import window, compare
    from pcm_observe import (os, re, hashlib, time, CLOCK, system_check, require, verify,
                             lines, fields, cget, DSP, AUDIO, snapshot)


def stopped_check():
    started = CLOCK()
    verify(lines(AUDIO+"hdmi"), dict(HDMIConnected="1", AudioData="0", Codec="NO_AUDIO"))
    verify(lines(AUDIO+"adec.p1"), dict(Connect="HDMI_PORT3", Start="0", Mute="1"))
    require(cget(91) == [1] and cget(92) == [2, 1, 0, 0, 1], "idle route changed")
    mixer = cget(81)
    require(mixer[5] == 0, "idle mute changed")
    links = sorted(s for s in lines(DSP+"dot_module_connection") if " -> " in s)
    targets = [s for s in links if " -> output_arc_" in s]
    ctl, out = re.fullmatch(
        r"\s*outctrlbin_([0-9a-f]{8})_[0-9a-f]{16}_out0 -> "
        r"output_arc_([0-9a-f]{8})_[0-9a-f]{16}_in0;\s*", single(targets)).groups()
    return dict(mixer=mixer, graph=hashlib.sha256(repr(links).encode()).hexdigest(),
                controller=ctl, output=out, duration_us=CLOCK()-started)


def single(seq):
    require(len(seq) == 1, "idle controller ambiguity")
    return seq[0]


def stopped_snapshot():
    started = CLOCK()
    a = stopped_check()
    s = lines(AUDIO+"sndout")
    arc = s[s.index("[ARC]")+1:s.index("[EARC]")]
    earc = s[s.index("[EARC]")+1:s.index("[BLUETOOTH]")]
    verify(arc, dict(Open="1", Connect="1", OutputCodec="PCM", Mute="0"))
    verify(earc, dict(EArcOnOff="On", Channel_num="0", Mix_option="1"))
    under = int(fields(earc, ["Underflow"])["Underflow"])
    root = DSP+"processors/dsp1/"
    verify(lines(root+"output_arc/"+a["output"]+"/prop"), {"underflow-count":"(int)%d" % under})
    verify(lines(root+"outctrlbin/"+a["controller"]+"/prop"), {"mute-output":"(bool)false"})
    return dict(a, arc_cache=0, controller_mute=0, underflow=under, duration_us=CLOCK()-started)


def idle_timing():
    system_check()
    try:
        snapshot()
    except ValueError as exc:
        refused = str(exc)
    else:
        raise ValueError("not the stopped-source condition")
    base = stopped_snapshot()
    runs = []
    for delay in (0, .65):
        start = CLOCK()
        report = window(base, 0, delay, stopped_snapshot)
        checked = stopped_check()
        elapsed = CLOCK()-start
        require(all(base[k] == v for k, v in checked.items() if k != "duration_us"), "changed")
        runs.append(dict(local_sleep_us=int(delay*1e6), observer=report,
                         check_duration_us=checked["duration_us"], check_finished_us=elapsed))
        if delay:
            time.sleep(.28)
    final = stopped_snapshot()
    compare(base, final, 0)
    return dict(mode="read-only / NO_AUDIO", pcm_decline=refused, baseline=base,
                runs=runs, final=final)
