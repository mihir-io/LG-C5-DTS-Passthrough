"""Prepare and verify a direct ARC baseline. No hardware access on import or by default."""
import ast
import base64
import json
import queue
import re
import subprocess
import sys
import threading
import time
import zlib

from advert_fedora import observe
from advert_read import base, source, ssh, stamp
from arc_edid import (AC3, CORE, DTS, DTS_HD, MAT, PCM, coding, descriptors, digest,
                      layout, propose, rebuild)
from arc_guard import arc_event, arc_link, arc_signal, arc_window
from firmware import HERE, check
from fedora_source import Peer, pack
from mat_activity import status
from mat_onn import moving

ALSA_DEFAULT = "alsa_output.pci-0000_00_03.0.hdmi-surround"
AC3_FILE = "b3b4d73ec7c6bc47cc5efacc366ee72dc87d13e4cc201977628f5ed6a0e998b6"
CARRIERS = {"PCM": digest(bytes(196608)),
            "AC3": "11687e79af69b045fc39e2ba50827ba485885a415a9a257c8600956d8779bf9b",
            "DTS": "59b5aa53025cc5269451d139909eef77840c591362e303946e9a255cadd79c2a"}


def carrier(codec):
    check(codec in CARRIERS, "no HD source on ARC")
    if codec == "AC3":
        data = (HERE / "build/cue/ac3-16.ac3").read_bytes()
        check(digest(data) == AC3_FILE, "Dolby source changed")
        def decode(*args):
            return subprocess.check_output(["ffmpeg", "-v", "error", "-xerror", "-f", "ac3",
                "-i", "pipe:0", "-frames:a", "32", *args, "pipe:1"], input=data, timeout=15)
        check(decode("-f", "s16le") == bytes(32*1536*6*2), "AC-3 control must be silent")
        data = decode("-c:a", "copy", "-f", "spdif")
        check(all(data[i:i+8] == bytes.fromhex("72f81f4e01000038")
                  for i in range(0, len(data), 6144)), "AC-3 framing")
    else:
        data = pack(codec)
    check(len(data) == 196608 and digest(data) == CARRIERS[codec], "wrong IEC carrier")
    return data


def fedora_endpoint(player):
    """Resolve the two verified HDMI endpoints by ELD for each new process."""
    probe = r'''def find_cards():
    found = {}
    for p in Path("/proc/asound").glob("card[0-9]*/eld*"):
        row = p.read_text()
        if not re.search(r"(?m)^eld_valid\s+1$",row):continue
        name = re.search(r"(?m)^monitor_name\s+(.+)$",row)
        if not name or name[1] not in ("LG TV SSCR2","RX-V571"):continue
        # Once the RX-V571 repeats the C5, both cables can report the
        # same monitor name and product ID. Bind to the PCI audio paths.
        driver=Path("/proc/asound/cards").read_text()
        kind=None
        for chip,eld in (("ATI","eld#0.0"),("Intel","eld#0.3")):
            if p.name==eld and re.search(r"(?m)^\s*"+p.parent.name[4:]+
                    r"\s+\[.*?\]: HDA-Intel - HDA "+chip+r" HDMI\s*$",driver):
                kind=chip
        must(kind and kind not in found,"ambiguous audio endpoint")
        found[kind]=p
    tv,receiver=found["ATI"],found["Intel"]
    must("LG TV SSCR2" in tv.read_text(),"not direct LG")
    must(tv.name=="eld#0.0" and tv.parent!=receiver.parent,"wrong TV connector")
    number=tv.parent.name[4:]
    alias=(tv.parent/"id").read_text().strip()
    must(number.isdigit() and alias in ("HDMI","HDMI_1"),"unknown LG device")
    return tv,receiver,number,alias
TV_ELD,RX_ELD,TV_CARD,TV_ID=find_cards()
'''
    start = player.index("def aes(")
    body = player[start:]
    for old, new, count in (
          ('"-c2"', '"-c"+TV_CARD', 2),
          ('Path("/proc/asound/card2/eld#0.0")','TV_ELD',1),
          ('Path("/proc/asound/card0/eld#0.3")','RX_ELD',1),
          ('"RX-V571" in RX_ELD.read_text()', 'any(n in RX_ELD.read_text() for n in ("RX-V571","LG TV SSCR2"))',1),
          ('Path("/proc/asound/card2/pcm3p/sub0/"+x)','(TV_ELD.parent/"pcm3p/sub0"/x)',1),
          ('"hdmi:CARD=HDMI_1,DEV=0', 'f"hdmi:CARD={TV_ID},DEV=0',2)):
        check(body.count(old)==count,"unexpected source endpoint code")
        body=body.replace(old,new)
    return player[:start]+probe+body


def source_program(codec, proposal, *, generated=False):
    """Reuse the finite TV-only ALSA player with an ARC-specific ELD check."""
    check(codec in CARRIERS, "no HD source on ARC")
    check(proposal.port == 3 and proposal == propose(3, proposal.stock, proposal.stock),
          "mismatched source proposal")
    raw = proposal.trial if codec == "DTS" else proposal.stock
    if generated:
        check(codec=="DTS" and layout(proposal.stock).audio.hex()=="26095707150750" and
              not layout(proposal.stock).speaker,"unexpected stock input")
        # LG creates this block on its own. Never send the HD extension.
        raw = rebuild(proposal.stock,bytes.fromhex("2c0957071507503d1ec05f7e07"),b"")
    formats = descriptors(layout(raw).audio)
    ids = {coding(x) for x in formats}
    check({"PCM":PCM, "AC3":AC3, "DTS":DTS}[codec] in ids, "missing codec")
    if generated:
        check(ids=={PCM,AC3,DTS,DTS_HD} and bytes.fromhex("3d1ec0") in formats,
              "unexpected generated input")
    elif codec == "DTS":
        check(CORE in formats and not ids & {DTS_HD, MAT}, "core only")
    src = source("fedora_player.py")
    old = '    if CODEC!="PCM":\n        must("] DTS\\n" in eld and "] DTS-HD" in eld,"no DTS descriptors")'
    new = r'''    codes={int(v,16) for v in re.findall(r"(?m)^sad\d+_coding_type\s+\[0x([a-fA-F0-9]+)\]",eld)}
    must({"PCM":1,"AC3":2,"DTS":7}[CODEC] in codes,"stale ELD")
    if CODEC=="DTS":must(not codes.intersection({11,12}),"HD mode on ARC")'''
    if generated:
        new = new.replace('not codes.intersection({11,12}),"HD mode on ARC"',
                          'codes=={1,2,7,11},"wrong LG proposal"')
    check(src.count(old) == 1 and src.count("start+90") == 1, "Fedora player changed")
    text = fedora_endpoint(src.replace(old, new).replace("start+90", "start+35"))
    data = base64.b64encode(zlib.compress(carrier(codec))).decode("ascii")
    script = ("CODEC=%r\nPIN=%r\nEDID=%r\nDATA=%r\n" %
              (codec, CARRIERS[codec], digest(raw), data)) + text
    compile(script, "<ARC Fedora>", "exec")
    return script.encode("ascii")


def tv_library(switch):
    """Select named read functions only. No mixer, driver or EDID writers."""
    text = base()
    if switch:
        text = text[:text.index("def lg_app(")] + source("input_switch_tv.py").split(
            "def menu_check(")[0] + text[text.index("def port_bytes("):]
    funcs = {"require", "raw", "system_check", "values", "audio_absent", "luna_audio",
             "request_audio", "profile", "edid_digest", "db_digest", "audio_events", "lines",
             "sound_call", "sound_luna", "lg_app", "foreground", "port_bytes", "edid_records",
             "identity_services", "cache_check"}
    constants = {"BUILD", "AUDIO", "CLOCK", "KEY", "ORIGINAL", "SERVICES"}
    parts = ["import hashlib,json,os,re,shlex,subprocess,time"]
    lines = text.splitlines()
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name in funcs:
            funcs.remove(node.name)
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and (
                node.targets[0].id in constants):
            constants.remove(node.targets[0].id)
        else:
            continue
        parts.append("\n".join(lines[node.lineno-1:node.end_lineno]))
    check(not funcs and not constants, "missing C5 getter")
    tv = source("arc_tv.py")
    parts.extend([source("arc_guard.py"),
                  tv if switch else tv.split("def arc_observe(")[0]])
    code = "\n".join(parts) + "\n"
    check(all(word not in code for word in ("setConfigs", "setSystemSettings", "updateEdid",
          "insmod", "rmmod", "cset", "restart", "dot_module", "dot_block")),
          "unsupported action")
    check(("\"launch\"" in code) == switch, "unexpected UI action")
    compile(code, "<ARC TV library>", "exec")
    return code


def tv_program(codec=None, stock_hash=None):
    if codec is None:
        last = "arc_snapshot()"
    else:
        check(codec in ("PCM", "AC3") and re.fullmatch("[a-f0-9]{64}", stock_hash),
              "stock source only")
        last = "stock_switch(%r,%r)" % (codec, stock_hash)
    code = tv_library(codec is not None) + "print(json.dumps("+last+"),flush=True)\n"
    return code.encode("ascii")


def control_preflight(snapshot, fedora):
    arc_link(snapshot, 1)
    check(snapshot["model"] == "TrueHD" and 0 <= snapshot["end"] - snapshot["begin"] < 4000000,
          "stock profile or timing")
    arc_signal(snapshot["sample"], 1, "PCM", 0, digest(bytes.fromhex(snapshot["ports"][0])))
    source_raw = bytes.fromhex(fedora["edid"])
    check(digest(source_raw) == fedora["digest"], "source readback")
    return propose(3, bytes.fromhex(snapshot["ports"][2]), source_raw)


def fedora_result(result, codec, target, *, audible=False, channels=False):
    expected_pin=CARRIERS[codec]
    if channels:
        from arc_channels import CHANNEL_PIN
        check(audible and codec=="DTS","channel source type")
        expected_pin=CHANNEL_PIN
    elif audible:
        from arc_sync import SYNC_PIN
        check(codec=="DTS","sync source type")
        expected_pin=SYNC_PIN
    events = result["events"]
    kind, (fmt, _, spec, aes, link, pin) = events[0]
    check(kind == "ready" and fmt == codec and pin == expected_pin and link == target and
          aes == [4 if codec == "PCM" else 6, 130, 0, 2] and "format: S16_LE" in spec and
          "channels: 2" in spec and any(x.startswith("rate: 48000 ") for x in spec),
          "source format or device")
    samples = events[1:-1]
    check(len(samples) >= 5 and all(k == "sample" and v[1] is True and v[2] == target
          for k, v in samples) and samples[-1][1][3] > samples[0][1][3], "source stalled")
    kind, end = events[-1]
    check(kind == "done" and result["exit"] == 0 and not result["stderr"] and
          end[0] == 0 and end[1] > 0 and end[2:] == [[4,130,0,2],"closed",ALSA_DEFAULT,""],
          "source did not restore")


def check_control(record):
    check(not record["errors"], "host error")
    codec, tv = record["codec"], record["tv"]
    check(codec in ("PCM", "AC3") and tv["codec"] == codec and not tv["errors"] and
          tv["guard"] == 0, "incomplete stock run")
    before = record["pre"]
    plan = control_preflight(before, record["fed_before"])
    check(control_preflight(tv["after"], record["fed_after"]) == plan, "post-test link")
    target = plan.hashes[0]
    for name, port in (("before",1), ("active",3), ("last",3), ("after",1)):
        snap = tv[name]
        arc_link(snap, port)
        check(all(snap[k] == before[k] for k in
              ("services","model","db","menu","cache","ports","state","info")), "control or EDID changed")
        if port == 1:
            check(snap["controls"] == before["controls"], "HDMI control records changed")
        check(0 <= snap["end"] - snap["begin"] < 4000000, "stale settings")
    check(tv["frames"], "no samples")
    slot = arc_window(tv["frames"], 3, codec, 0, target)
    check(arc_signal(tv["last"]["sample"], 3, codec, 0, target) == slot,
          "decoder changed during readback")
    check(tv["before"]["end"] <= tv["switch"] < tv["active"]["begin"] <=
          tv["active"]["end"] <= tv["frames"][0]["begin"] and
          tv["frames"][-1]["end"] <= tv["last"]["begin"] < tv["after"]["begin"],
          "timeline")
    if codec == "AC3":
        check(arc_event(tv["log"], tv["switch"], tv["last"]["end"], codec, slot)
              <= tv["frames"][-1]["end"] - 1600000, "late Dolby callback")
    fedora_result(record["fed"], codec, target)
    check(all(b > a > 0 for a,b in (record["nhk_before"],record["nhk_after"])), "NHK paused")
    return plan


def nhk_frames():
    frames = moving("nhk")
    playback = status()
    # A stale Kodi track can be listed briefly while HDMI audio is reopening.
    # Let the existing mixer check resolve it. Never accept two active players.
    for _ in range(3):
        if playback["app"]!="NHK" or playback["started"]!=2:
            break
        time.sleep(.45)
        playback = status()
    check(playback["app"] == "NHK" and playback["started"] == 1 and
          frames[1] > frames[0] > 0, "NHK unavailable")
    return frames


def run_stock(pipe, pin, tag, codec="inspect"):
    """Operator entry. Requires the direct ARC connection and moving NHK on HDMI 1.
    A plain module invocation only compiles the offline observer.
    """
    check(codec in ("inspect", "PCM", "AC3") and re.fullmatch("[a-z0-9-]{1,28}", tag),
          "stock scope")
    directory = HERE / "build/regular-arc"
    directory.mkdir(exist_ok=True, parents=True)
    filename = directory / (tag+".json")
    check(not filename.exists(), "capture exists")
    result = dict(utc=stamp(), codec=codec, errors=[])
    cmd = ssh(pipe, pin)
    try:
        snapshot = result["pre"] = json.loads(subprocess.check_output(
            cmd, input=tv_program(), timeout=35))
        result["fed_before"] = observe()
        if codec == "inspect":
            return snapshot
        plan = control_preflight(snapshot, result["fed_before"])
        player = source_program(codec, plan)
        result["nhk_before"] = nhk_frames()
        script = tv_program(codec, plan.hashes[0])
        cmd[-1] = "python3 -IBS -u -c 'import sys;exec(sys.stdin.buffer.read(%d))'" % len(script)
        peer = Peer(codec, player)
        tv = None
        try:
            kind, data = peer.q.get(timeout=10)
            check(kind == "ready" and data[0] == codec and data[4] == plan.hashes[0], "source declined")
            peer.send(b"K")
            tv = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            tv.stdin.write(script)
            tv.stdin.flush()
            done = queue.Queue()
            threading.Thread(target=lambda:done.put(tv.stdout.readline()), daemon=True).start()
            end = time.monotonic()+48
            while True:
                try:
                    result["tv"] = json.loads(done.get(timeout=.3))
                    break
                except queue.Empty:
                    check(time.monotonic() < end and peer.proc.poll() is None, "source or TV expired")
                    peer.send(b"K")
        finally:
            try:
                if tv:
                    tv.stdin.close()
            finally:
                try:
                    result["fed"] = peer.close()
                finally:
                    if tv:
                        result["observer_exit"] = tv.wait(timeout=55)
                        result["observer_stderr"] = tv.stderr.read().decode("ascii","replace")[-560:]
                        check(result["observer_exit"] == 0 and not result["observer_stderr"],
                              "TV observer error")
        result["fed_after"] = observe()
        result["nhk_after"] = nhk_frames()
        check_control(result)
        return result
    except Exception as exc:
        result["errors"].append(type(exc).__name__ + " " + str(exc)[:140])
        raise
    finally:
        with filename.open("x", encoding="utf-8") as fp:
            json.dump(result, fp, indent=2)


if __name__ == "__main__":
    print("Offline ARC observer compiled. Bytes", len(tv_program()))
