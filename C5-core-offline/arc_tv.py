"""C5 observation functions. Supplied with the same small webOS getters as eARC."""
import os
import select
import signal


def arc_outputs():
    """Read the physical ARC switch and all three output paths in a single sample."""
    with open(AUDIO+"sndout","r",encoding="ascii") as f:
        data = f.read(32768).splitlines()
    sections = {}
    current = {}
    for line in data:
        if line.startswith("["):
            current = sections[line] = {}
        elif "=" in line:
            key, value = line.split("=",1)
            current[key] = value
    def fields(name,keys):
        return [sections[name][k] for k in keys.split()]
    detail = {k:sections["[ARC]"].get(k) for k in
              ("ArcOnOff","ArcMode","Underflow","OutputChannel","Set_type","Mix_option","Sample_rate")}
    return [CLOCK(), fields("[OPTIC]","Open Connect Light Mute OutputCodec Codec_type Channel_num Sample_rate"),
            fields("[ARC]","Open Connect Mute OutputCodec Codec_type Channel_num"),
            fields("[EARC]","EArcOnOff Codec_type Channel_num"), detail]


def arc_owner():
    path = "/sys/module/earc_route"
    return os.stat(path).st_ino if os.path.isdir(path) else 0


def arc_frame(port):
    begin = CLOCK()
    hdmi = values("hdmi")
    decoders = []
    for n in ("adec.p0", "adec.p1", "adec.p2", "adec.p3"):
        if os.path.isfile(AUDIO+n):
            d = values(n)
            decoders.append([d.get(k) for k in ("Connect","Start","Mute","CurCodec","SrcChannel","Open")])
    out = arc_outputs()
    extra = out.pop()
    return dict(begin=begin, hdmi=[hdmi.get(k) for k in
                ("HDMIConnected", "AudioData", "Codec", "SamplingRate", "N", "CTS")],
                decoders=decoders, outputs=out, arc_on=extra["ArcOnOff"], arc_fields=extra,
                edid=edid_digest(port), owner=arc_owner(), end=CLOCK())


def arc_snapshot():
    system_check()
    begin = CLOCK()
    front = foreground()
    menu = {}
    for cat, keys in (("sound", ["soundOutput", "soundOutputDigital", "eArcSupport",
                                 "inputAudioFormatHDMI1", "inputAudioFormatHDMI3"]),
                      ("other", ["simplinkEnable"])):
        reply = sound_call("getSystemSettings", dict(category=cat, keys=keys))
        require(reply.get("returnValue") is True, "settings unavailable")
        menu.update({k:reply["settings"].get(k) for k in keys})
    state = luna_audio("getARCState")
    info = luna_audio("getARCEDIDInfo")
    # Allowlist public audio details. Keep device identifiers out of captures.
    route = {k:state.get(k) for k in ("audioDeviceType", "arcActivation", "arcProfile",
             "arcSADs", "arcCapability", "setSystemAudioMode", "systemAudioMode", "earcCapability",
             "advancedEarcCapability")}
    desc = {k:info.get(k) for k in ("eARC", "arcHDMIPort", "earcSADs", "earcSADB", "edidInfo")}
    target = 3 if front == "com.webos.app.hdmi3" else 1
    record = dict(begin=begin, front=front, owner=arc_owner(), stock=audio_absent(),
                  menu=menu, state=route, info=desc, model=profile(), db=db_digest(),
                  ports=[port_bytes(n).hex() for n in range(1,5)],
                  controls=edid_records(), services=identity_services(), cache=cache_check(),
                  sample=arc_frame(target))
    # webOS puts the most recently updated row first. Use a stable port order.
    rows = record["controls"].get("data",[])
    rows.sort(key=lambda row:row["inputPort"],reverse=True)
    require(foreground() == front and record["owner"] == arc_owner(), "changed during read")
    record["end"] = CLOCK()
    return record


def arc_observe(seconds):
    start = CLOCK()
    frames = []
    while CLOCK() < start + seconds*1000000:
        frame = arc_frame(3)
        frames.append(frame)
        if frame["owner"] or not audio_absent():
            raise ValueError("stock control interrupted")
        arc_path_check(frame["outputs"])
        if select.select([0], [], [], .185)[0] and os.read(0,1) != b"K":
            raise ValueError("control cancelled")
    return frames


def arc_back():
    if foreground() == "com.webos.app.hdmi3":
        require(lg_app("launch", 1)["ok"], "HDMI 1 request failed")
    deadline = CLOCK() + 7000000
    while CLOCK() < deadline:
        if foreground() == "com.webos.app.hdmi1":
            h = values("hdmi")
            if h["Codec"] == "PCM" and h["AudioData"] == "1":
                return
        time.sleep(.3)
    raise ValueError("HDMI 1 PCM return unconfirmed")


def arc_lease():
    """Independent return to HDMI 1 on a closed pipe or stalled control."""
    rd, wr = os.pipe()
    pid = os.fork()
    if not pid:
        os.close(wr)
        try:
            if select.select([rd], [], [], 40)[0] and os.read(rd, 1) == b"D":
                os._exit(0)
            arc_back()
            os._exit(2)
        except BaseException:
            os._exit(3)
    os.close(rd)
    return pid, wr


def stock_switch(codec, source_hash):
    """Only for silent PCM and AC-3. The sole UI action is a bounded input switch."""
    require(codec in ("PCM", "AC3"), "stock codecs only")
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGPIPE, signal.SIG_IGN)
    r = dict(codec=codec, errors=[])
    before = r["before"] = arc_snapshot()
    arc_link(before, 1)
    require(before["model"] == ORIGINAL and edid_digest(3) == source_hash and
            before["end"] - before["begin"] < 4000000, "stale or changed baseline")
    arc_signal(before["sample"], 1, "PCM", 0, edid_digest(1))
    pid, write_fd = arc_lease()
    try:
        r["switch"] = CLOCK()
        require(lg_app("launch", 3)["ok"], "HDMI 3 request failed")
        deadline = CLOCK() + 5500000
        while foreground() != "com.webos.app.hdmi3":
            require(CLOCK() < deadline, "HDMI 3 unavailable")
            time.sleep(.2)
        time.sleep(.85)
        r["active"] = arc_snapshot()
        arc_link(r["active"], 3)
        require(edid_digest(3) == source_hash, "source EDID changed")
        first = audio_events()
        r["frames"] = arc_observe(7)
        r["last"] = arc_snapshot()
        r["log"] = list(dict.fromkeys(first+audio_events()))
        arc_link(r["last"], 3)
    except Exception as e:
        r["errors"].append(str(e)[:120])
    finally:
        try:
            arc_back()
            os.write(write_fd, b"D")
        except Exception as e:
            r["errors"].append("return "+str(e)[:100])
        finally:
            os.close(write_fd)
            r["guard"] = os.waitpid(pid, 0)[1]
        r["after"] = arc_snapshot()
    return r
