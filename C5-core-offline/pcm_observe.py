"""Read-only observation of this C5's idle HDMI 1 to eARC path.
No network, playback, control writes, filesystem output or service calls.
Use isolated Python with bytecode disabled. Each property file closes before
the next one opens. The checks are deliberately specific to this PCM route.
"""
import hashlib
import json
import os
import re
import subprocess
import time

BUILD = "516afa55cb3c61ad6c075d288439df6573ad267e"
AUDIO = "/proc/lgtv-driver/audio/"
DSP = "/proc/aaudio/"
MIXER = "/usr/bin/amixer"
NAMES = {81: ("Mute Output", 14), 91: ("Sndout EARC OnOff", 1),
         92: ("Sndout EARC Outputtype", 5)}
PCM = [2, 1, 2, 0, 0]
KEYS = ("Set_type", "Codec_type", "Channel_num", "Sample_rate", "Mix_option")
CLOCK = lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1000


def require(condition, msg):
    if not condition:
        raise ValueError(msg)


def raw(path):
    with open(path, "rb") as f:
        data = f.read(131072)
    require(0 < len(data) < 131072, "short or oversized diagnostic")
    return data


def system_check():
    require(os.uname().release == "5.4.268-329.ptl4tv.5" and
            bytes.fromhex(BUILD) in raw("/sys/kernel/notes"), "different build")
    require(int(raw("/sys/module/aud/parameters/audio_imc_sync_timeout")) == 5,
            "different driver timeout")


def cget(n):
    title, size = NAMES[n]
    out = subprocess.check_output([MIXER, "-c", "0", "cget", "numid=" + str(n)],
                                  stdin=subprocess.DEVNULL, timeout=.25)
    name, layout, data = [s.strip() for s in out.decode("ascii").splitlines()]
    require(name == "numid=%d,iface=MIXER,name='%s'" % (n, title) and
            layout == "; type=INTEGER,access=rw------,values=%d,min=0,max=16777215,step=0" % size
            and re.fullmatch(r": values=\d+(,\d+)*", data), "mixer layout")
    values = [int(s) for s in data.split("=")[1].split(",")]
    require(len(values) == size and (n != 81 or set(values) <= {0, 1}), "mixer values")
    return values


def fields(lines, keys):
    data = {}
    for s in lines:
        key, sep, val = s.partition("=")
        if key in keys:
            require(sep and val and key not in data, "duplicate or blank " + key)
            data[key] = val
    require(set(data) == set(keys), "absent status " + ",".join(set(keys)-set(data)))
    return data


def verify(lines, expected):
    require(fields(lines, expected) == expected, "unexpected " + "/".join(expected))


def lines(path):
    return raw(path).decode("ascii").splitlines()


def graph():
    blocks, links = [], []
    for kind, lst in (("block", blocks), ("module", links)):
        for line in lines(DSP + "dot_" + kind + "_connection"):
            if "->" in line:
                a, arrow, b, *_ = line.strip().split()
                require(arrow == "->", "graph syntax")
                lst.append((a, b.rstrip(";")))
    for a, b in (("input_1_out100", "decoder_1_in100"),
                 ("decoder_1_out100", "renderer_1_in100"),
                 ("renderer_1_out100", "mixer_0_in100"),
                 ("mixer_0_out100", "output_3_in0")):
        require([(x, y) for x, y in blocks if x == a or y == b] == [(a, b)], "block link")

    # Keep opaque node identities for comparing two reads. Return only the
    # digest and the audio instance names. Shared buffers are distinct nodes.
    digest = hashlib.sha256(repr((sorted(blocks), sorted(links))).encode()).hexdigest()
    def node(text, port):
        if re.fullmatch(r"shared_buf_[0-9a-f]+", text):
            return text, ""
        m = re.fullmatch(r"([a-z][a-z0-9_]*_[0-9a-f]{8})(?:_[0-9a-f]{16})?_"
                         + port + r"([0-9]*)", text)
        require(m, "module syntax")
        return m.groups()
    edges = [(node(a, "out"), node(b, "in")[0]) for a, b in links]
    src, = {a for (a, _), b in edges if a.startswith("hdmi1_")}
    def walk(start_port, types):
        cur = src
        steps = {}
        for i, label in enumerate(types.split()):
            nxt, = [b for (a, p), b in edges if a == cur and (i or p == start_port)]
            require(sum(b == nxt for a, b in edges) == 1 and
                    nxt.rsplit("_", 1)[0] == label, "ambiguous path to " + label)
            steps[label] = cur = nxt
        return cur, steps
    dec, _ = walk("0", "input_queue decoderbin")
    out, path = walk("1", "input_queue bypass gluepw shared_buf gluepr queue lipsync delay "
                          "gain bypass gluepw shared_buf gluepr queue outctrlbin output_arc")
    return dict(graph=digest, source=src, decoder=dec, gain=path["gain"],
                controller=path["outctrlbin"], output=out)


def route():
    # No property files and no sndout. This check is also available to the
    # separate process while a property reader is busy.
    verify(lines(AUDIO+"hdmi"), dict(HDMIConnected="1", AudioData="1", Codec="PCM",
                                     SamplingRate="48000"))
    verify(lines(AUDIO+"adec.p1"), dict(Open="1", Connect="HDMI_PORT3", Start="1",
           AdecPortNum="1", UserCodec="PCM", CurCodec="PCM", SrcCodec="PCM",
           SrcChannel="2", SrcSamplingRate="48000", Mute="0", OutputCodec="PCM"))
    return graph()


def snapshot():
    start = CLOCK()
    a = route()
    require(cget(91) == [1] and cget(92) == PCM, "eARC mixer route")
    levels = cget(81)
    status = lines(AUDIO+"sndout")
    arc = status[status.index("[ARC]")+1:status.index("[EARC]")]
    earc = status[status.index("[EARC]")+1:status.index("[BLUETOOTH]")]
    misc = status[status.index("[Misc]")+1:]
    verify(misc, dict(ConnectedAdec="1", MainAudioOutput="ADEC1", MainAudioPort="1"))
    fmt = dict(zip(KEYS, map(str, PCM)))
    verify(arc, dict(Open="1", Connect="1", OutputCodec="Pass-Through", **fmt))
    verify(earc, dict(EArcOnOff="On", **fmt))
    under = int(fields(earc, ["Underflow"])["Underflow"])
    cache = fields(arc, ["Mute", "Underflow"])
    require(str(under) == cache["Underflow"] and under >= 0 and
            cache["Mute"] == str(levels[5]), "inconsistent driver cache or counter")

    def props(key, dsp):
        name, uid = a[key].rsplit("_", 1)
        return lines(DSP+"processors/dsp%d/%s/%s/prop" % (dsp, name, uid))
    verify(props("source", 0), {"hdmi-port":"(int)3", "sampling-freq":"(int)48000",
          "start":"(int)1", "mode":"(int)0", "codec":"(int)0", "drop":"(bool)false",
          "drop-output-data":"(bool)false"})
    verify(props("gain", 2), {"mute-input":"(bool)false", "mute-output":"(bool)false"})
    verify(props("output", 1), {"output-channels":"(int)2",
          "underflow-count":"(int)%d" % under, "drop-output-data":"(bool)false"})
    ctl = props("controller", 1)
    verify(ctl, {"drop-output-data":"(bool)false"})
    muted = fields(ctl, ["mute-output"])["mute-output"]
    require(muted in ("(bool)false", "(bool)true"), "controller mute type")
    require(route() == a, "route changed within sample")
    return dict(a, mixer=levels, arc_cache=int(cache["Mute"]), controller_mute=int(muted=="(bool)true"),
                underflow=under, pcm=PCM, duration_us=CLOCK()-start)


def observed(row):
    return (row["mixer"][5], row["arc_cache"], row["controller_mute"])


def identity(row):
    return {k: (v[:5]+v[6:] if k == "mixer" else v)
            for k, v in row.items()
            if k not in ("duration_us", "arc_cache", "controller_mute", "underflow")}


def preview():
    system_check()
    rows = []
    for _ in range(3):
        if rows:
            time.sleep(.08)
        r = snapshot()
        require(observed(r) == (0, 0, 0), "TV output not at idle baseline")
        if rows:
            require(identity(r) == identity(rows[0]) and r["underflow"] == rows[0]["underflow"],
                    "unstable baseline")
        rows.append(r)
    return dict(build=BUILD, mode="read-only", samples=rows)
