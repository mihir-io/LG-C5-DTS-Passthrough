"""Pure Python route checks shared by the offline review and C5 observer."""
import re


def require_arc(test, reason):
    if not test:
        raise ValueError(reason)


def arc_link(snapshot, port, owner=0, *, regenerated=False):
    """Check route identity independently of the HDMI codec and log labels."""
    state, info = snapshot["state"], snapshot["info"]
    menu = snapshot["menu"]
    require_arc(snapshot["front"] == "com.webos.app.hdmi"+str(port) and port in (1, 3),
                "unexpected foreground")
    require_arc(snapshot["owner"] == owner and snapshot["stock"] == (owner == 0),
                "unexpected driver")
    require_arc(menu["soundOutput"] == "external_arc" and
                menu["soundOutputDigital"] == "passThrough" and menu["eArcSupport"] in ("on","off")
                and menu["inputAudioFormatHDMI"+str(port)] == "bitstream"
                and menu["simplinkEnable"] == "on", "ARC settings")
    # The actual Yamaha handshake keeps eARC support enabled. Even the
    # EDID service reports eARC=true while the hardware is in ARC mode.
    expected = "26095707150750"
    if regenerated:
        require_arc(owner>0 and snapshot["model"]=="TrueHD+dts",
                    "regenerated profile outside trial")
        expected = "2c0957071507503d1ec05f7e07"
    direct = (menu["eArcSupport"] == "on" and info.get("eARC") is True
              and state.get("arcProfile") == "AC3" and state.get("earcCapability") == ["DD","PCM"]
              and info.get("earcSADs") == expected and info.get("earcSADB") == ""
              and snapshot["sample"].get("arc_on") == "1")
    require_arc(state.get("arcActivation") == "ARC" and state.get("audioDeviceType") == "arc"
                and (direct or (not regenerated and info.get("eARC") is False and menu["eArcSupport"] == "off"))
                and info.get("arcHDMIPort") == 2,
                "regular ARC handshake unconfirmed")
    require_arc(set(snapshot["services"]) == {"arccontroller.service", "extinput-integration.service",
                                              "eim.service"} and all(
        re.search(r"(?m)^MainPID=[1-9]\d*$", row) and
        re.search(r"(?m)^ActiveEnterTimestampMonotonic=[1-9]\d*$", row)
        for row in snapshot["services"].values()), "audio service unavailable")
    arc_path_check(snapshot["sample"]["outputs"])


def arc_path_check(outputs):
    _, optical, arc, earc = outputs
    # On this boot even the pre-cable OREI baseline had Mute=0 on a closed optic.
    require_arc(optical[:3] == ["0", "0", "0"] and optical[3] in ("0","1") and arc[:3] == ["1", "1", "0"]
                and earc[0] == "Off", "inactive or additional output")


def arc_signal(frame, port, codec, owner, edid):
    require_arc(codec in ("PCM", "AC3", "DTS") and port in (1, 3), "unexpected format")
    require_arc(frame["edid"] == edid and frame["owner"] == owner, "EDID or driver changed")
    require_arc(frame["begin"] <= frame["outputs"][0] <= frame["end"] and
                0 <= frame["end"] - frame["begin"] < 300000, "slow audio snapshot")
    arc_path_check(frame["outputs"])
    require_arc(frame.get("arc_on") == "1", "regular ARC inactive")
    out = frame["outputs"][2]
    require_arc(out[3] in (("PCM", "Pass-Through") if codec == "PCM" else ("Pass-Through",)),
                "unexpected ARC output selection")
    hdmi = frame["hdmi"]
    require_arc(hdmi[:4] == ["1", "1", codec, "48000"] and
                all(str(v).isdigit() and int(v) > 0 for v in hdmi[4:6])
                and len(hdmi) == 6, "missing live HDMI clock or data")
    require_arc(len(frame["decoders"]) >= 2 and all(len(d) == 6 and d[1] in ("0","1")
                for d in frame["decoders"]), "incomplete decoder state")
    active = [(i, d) for i, d in enumerate(frame["decoders"]) if d[1] == "1"]
    require_arc(len(active) == 1, "no unique decoder")
    index, d = active[0]
    require_arc(index in (0, 1) and d[0] == ("HDMI_PORT1" if port == 3 else "HDMI_PORT3")
                and d[2] == "0" and d[5] == "1", "wrong or muted decoder")
    require_arc(d[3] in (("UNKNOWN", "DTS") if codec == "DTS" else (codec,)),
                "decoder mismatch")
    if codec == "DTS":
        # The C5 may report the compressed stream's six channels after
        # offering only core. The host validates the two-channel IEC wire
        # separately against ALSA and the hash of the 5.1 carrier.
        six = (port == 3 and edid == "f2e4c2b36cb7f3aea9799bf26657a14a9349cddfccb1a54778bf2c005f204012"
               and d[4] == "6")
        require_arc(owner > 0 and (d[4] == "2" or six) and hdmi[2] == "DTS", "DTS carrier")
    return index


def arc_window(frames, port, codec, owner, edid):
    """Require a continuous stable tail. An earlier good interval cannot pass."""
    require_arc(len(frames) >= 5, "short sample window")
    require_arc(all(f["owner"] == owner and f["edid"] == edid and
                    f["hdmi"][2] in ("PCM","NO_AUDIO",codec) for f in frames),
                "driver, input format or profile changed")
    for frame in frames:
        arc_path_check(frame["outputs"])
        require_arc(frame.get("arc_on") == "1", "regular ARC dropped")
    tail = [f for f in frames if f["end"] >= frames[-1]["end"] - 2300000]
    require_arc(len(tail) >= 5 and tail[-1]["end"] - tail[0]["begin"] >= 1600000,
                "short stable tail")
    require_arc(all(0 <= b["begin"] - a["end"] < 550000 for a,b in zip(tail, tail[1:])),
                "sampling gap")
    slots = {arc_signal(f, port, codec, owner, edid) for f in tail}
    require_arc(len(slots) == 1 and len({tuple(f["outputs"][2]) for f in tail}) == 1,
                "output changed")
    return slots.pop()


def arc_event(log, start, end, codec, slot):
    """Only accept a new output callback for this switch. Both links may
    print 'eARC Output Format' because they share one kernel output.
    """
    require_arc(codec in ("PCM", "AC3", "DTS") and slot in (0, 1), "event type")
    callbacks, accepts = [], []
    for line in log:
        match = re.match(r"^\[\s*(\d+)\.(\d{6})\]", line)
        if not match:
            continue
        when = int(match[1])*1000000 + int(match[2])
        if not start < when <= end:
            continue
        if "_cb_output_status" in line and " ARC " in line:
            callbacks.append((when, line))
        if "hd status codec=" in line and line.endswith(": accepted"):
            accepts.append((when, line))
    label = {"AC3":"ac3", "PCM":"pcm", "DTS":"???"}[codec]
    require_arc(callbacks and re.search(r"\bARC "+re.escape(label)+
                r" 2 ch \d+ acmod 48000 Hz\.?$", callbacks[-1][1]), "missing fresh ARC callback")
    if codec == "DTS":
        require_arc(len(accepts) == 1 and 0 <= callbacks[-1][0] - accepts[0][0] < 100000
                    and ("codec=5 output-type=3 matched="+str(slot)+" ") in accepts[0][1]
                    and ("adec%d-codec=48 started=1" % slot) in accepts[0][1]
                    and ("decoder=%d: accepted" % slot) in accepts[0][1],
                    "DTS event missing or unrelated")
    else:
        require_arc(not accepts, "unexpected driver activity")
    return callbacks[-1][0]
