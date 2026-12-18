"""Execute the C5's saved control, routing and format paths in private CPUs.

The eARC path, DSP, connector status, ALSA requests and event are fixtures.
No live loader, hardware access, runtime addresses or modified image.
"""
import json
import runpy
import struct
import subprocess
import sys
from hashlib import sha256

from firmware import HERE, INPUTS, check, load

sys.path.insert(0, str(HERE / ".cache/py"))
from arc_edid import BUILTIN, BUILTIN_DTS, Selector, digest, layout, propose, rebuild
from card_target import IMPLEMENTATION, pinned
from compare_card import ROOT, sources
from lg_audio import (AUDIO, CALLBACK, CODEC, CONTROL, EARC_CTL, INPUT, LINK, OUT,
                      PC, ROUTE, ROUTER, SINK, START, STATUS, STOP, X0, word_at)
from output import OutputC5, payload
from policy import Policy
from validate import toolchain


class Rules(Policy):
    entry = "arc_fixture"

    def flags(self, slot, mask, codec, opened, started, output, event, matched):
        return self._run(self.entry, slot, mask, codec, opened, started, output, event, matched)


def build_rules():
    sources()
    pinned(ROOT, "audio-implementation.txt", IMPLEMENTATION)
    cc, version, env = toolchain()
    path = HERE / "build/arc_fixture.elf"
    command = [cc, "cc", "-target", "aarch64-freestanding-none", "-std=c11", "-O2",
               "-mgeneral-regs-only", "-ffreestanding", "-fno-stack-protector",
               "-fno-pie", "-nostdlib", "-Wl,-e,arc_fixture", "-Wl,-u,arc_input",
               "-o", str(path), "arc_fixture.c"]
    subprocess.run(command, cwd=HERE, env=env, timeout=90, check=True)
    return Rules(path.read_bytes()), version


def control(image, name):
    string = image.index(name.encode() + b"\0")
    ref = struct.pack("<Q", LINK + string)
    check(image.count(ref) == 1, "ambiguous mixer control")
    return word_at(image, image.index(ref)+40, 8) - LINK


class ArcCPU(OutputC5):
    # LG's audio-codec conversion for set-type 1.
    nested = OutputC5.nested | {0xc4a7f0}

    def setup(self, slot, rules, enabled, earc):
        self.reset(index=slot)
        self.rules, self.enabled = rules, enabled
        self.matched = None
        self.before_route = []
        self.events = []
        self.w(ROUTER+0x19b, int(earc), 1)
        port = 1 if slot == 0 else 3
        self.w(AUDIO+slot*16+8, port)
        self.w(INPUT+0x30, port)

    def decision(self, event=0):
        return self.rules.flags(self.index, self.r(OUT+0x14), self.r(self.adec+20),
            self.r(self.adec+8, 1), self.r(self.adec+10, 1), self.r(SINK+44), event,
            2 if self.matched is None else self.matched)

    def _instruction(self, u, pc, size, data):
        # Model only the existing audio package decisions in the emulator.
        # Admission is assumed for the route-only control as well.
        if pc == CODEC + 0xd0:
            check(u.reg_read(X0) == 0 and self.r(self.adec+20) == 48, "DTS admission fixture")
            u.reg_write(X0, 1)
        if self.enabled and word_at(self.image, pc) & 0xfc000000 == 0x94000000:
            prop = u.reg_read(X0+1)
            if (0xc1c910 <= pc < 0xc1cdf0 and prop < len(self.image)
                    and self.image[prop:prop+9] == b"codec=%d\0"):
                u.reg_write(X0+2, self.rules._run("arc_input", 4, 48000, 0, u.reg_read(X0+2)))
        if pc == ROUTE:
            args = tuple(u.reg_read(X0+i) for i in range(5))
            self.before_route.append(args)
            if self.enabled and args[:2] == (self.index, OUT) and self.decision() & 1:
                self.matched = self.index
                u.reg_write(X0+2, 0)
                u.reg_write(X0+3, 1)
        if pc == 0xc2bd90:
            event = u.reg_read(X0+6) & 0xffffffff
            check(event in (0, 5), "unexpected callback in core fixture")
            accepted = bool(self.enabled and self.matched == self.index and self.decision(event) & 2)
            self.events.append((event, accepted))
            if accepted:
                u.reg_write(PC, 0xc2be8c)
                return
        super()._instruction(u, pc, size, data)

    def send_control(self, entry, fields):
        for i, value in enumerate(fields):
            self.w(CONTROL + 0x48 + i*8, value, 8)
        check(self.run(entry, 0, CONTROL) == 0, "mixer control")

    def inject(self, event):
        self.u.mem_write(STATUS, payload(event))
        check(self.run(CALLBACK, STATUS, 16, SINK) == 0, "format event")


def kernel_replay():
    rules, version = build_rules()
    image, _ = load()
    legacy = control(image, "Sndout ARC Outputtype")
    check(legacy == 0xc4f370 and control(image, "Sndout EARC Outputtype") == EARC_CTL,
          "different output controls")
    names = [word_at(image, 0x14c1360+8*i, 8) - LINK for i in (2, 3)]
    check([image[n:n+8].split(b"\0")[0] for n in names] == [b"OPTIC", b"ARC"],
          "output type labels")
    # These are independent upstream decisions. A route match alone does
    # not authenticate an output event, or vice versa.
    for slot in (0, 1):
        good = [slot, 32, 48, 1, 1, 3, 5, slot]
        check(rules.flags(*good) == 3, "no core rule")
        for position, value, forbidden in ((1, 4, 1), (1, 36, 1), (2, 21, 3), (3, 0, 1),
                (4, 0, 3), (5, 2, 2), (6, 0, 2), (6, 7, 2), (7, 1-slot, 2)):
            bad = good.copy()
            bad[position] = value
            check(not rules.flags(*bad) & forbidden, "decision out of scope")
        check(rules.flags(slot, 32, 51, 1, 1, 3, 7, slot) == 7, "HD capability changed")
    cpu = ArcCPU(image)
    result = []
    for slot in (0, 1):
        for earc in (False, True):
            active, inactive = (EARC_CTL, legacy) if earc else (legacy, EARC_CTL)
            # Only fallback was captured on eARC. Vary the assumed controls
            # for regular ARC and always issue a separate PCM return.
            fallback = (2, 1, 0, 0, 1)
            cases = [(False, fallback, 0), (True, fallback, 0)]
            if not earc:
                cases += [(True, (1, 5, 2, 48000, 0), 0), (True, (2, 5, 2, 48000, 1), 2)]
            for enabled, fields, before in cases:
                cpu.setup(slot, rules, enabled, earc)
                check(cpu.ctl(CODEC, 48) == 0 and cpu.ctl(START) == 0, "decoder start")
                cpu.send_control(inactive, fallback)
                check(not cpu.before_route, "inactive control dispatched")
                cpu.send_control(active, fields)
                check(cpu.before_route == [(slot, OUT, before, 0, 0)], "LG route arguments")
                check(cpu.arguments("route_effective") == [(slot, OUT, 0, int(enabled), 0)]
                      and cpu.arguments("output_set_format")[-1][:5] ==
                      (SINK, 0, 2, 48000, int(enabled)), "format or bypass")
                check(cpu.edges == ({"renderer", "mixer"} if enabled else set()), "route links")
                check(any(k == "codec=%d" and v == (5 if enabled else 0)
                          for _, k, v in cpu.props), "input property")
                cpu.inject(5)
                flags = int(enabled)
                check(cpu.events == [(5, enabled)] and cpu.r(SINK+0x44) == 5 * flags
                      and cpu.format_words() == (flags, 48000, (flags,)*3)
                      and cpu.mute_words() == (0, 0, 0), "core output")
                # A deliberate return to PCM with the trial decisions disabled.
                cpu.enabled = False
                cpu.inject(0)
                cpu.send_control(active, fallback)
                check(cpu.ctl(STOP) == 0 and not cpu.edges and not cpu.ingress
                      and not cpu.r(cpu.adec+10, 1) and cpu.r(SINK+0x44) == 0
                      and cpu.format_words() == (0, 48000, (0,)*3), "PCM recovery")
                result.append(dict(control="eARC" if earc else "ARC", slot=slot,
                                   assumed=fields, decisions=enabled, non_pcm=flags))
    return dict(compiler=version, image=sha256(image).hexdigest(), controls=result)


def parser(replay, folder, original):
    """Execute the real property branches and block lookups. Supply JSON
    accessors and string copies in memory, stopping before any display I/O.
    Only the two audio keys are replayed. HPD and CEC are outside this CPU.
    """
    arm, stack = replay["arm"], replay["SP"]
    obj, temp, params = stack+0x2d4, 0x146000, 0x142000

    class Properties(replay["Replay"]):
        def step(self, cpu, pc, size, ctx):
            a, b = cpu.reg_read(replay["A"]), cpu.reg_read(replay["B"])
            if pc == 0x25c00:
                self.key = bytes(cpu.mem_read(b,44)).split(b"\0")[0].decode()
            elif pc == 0x1401c:                  # JValue.hasKey
                self.seen.append(self.key)
                cpu.reg_write(replay["A"], int(self.key in self.properties))
            elif pc in (0x13968, 0x141a0, 0x14578, 0x2b4b8):
                pass                            # lifetime and JSON temporaries
            elif pc == 0x1395c:                 # JValue.asBool
                value = self.properties[self.key]
                check(type(value) is bool, "selector type")
                cpu.mem_write(b, bytes([value]))
            elif pc == 0x25e44:
                self.string(a, 0x15a000, self.properties[self.key])
            elif pc == 0x25ebc:
                cpu.mem_write(a, bytes(cpu.mem_read(b,12)))
            else:
                return super().step(cpu, pc, size, ctx)
            cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    r = Properties(folder, 0)
    r.words(0x50688, 2025)
    r.string(obj+0x294, 0x15a000, original.stored)
    r.cpu.mem_write(obj+0x290, bytes([original.dynamic]))

    def select(values, model):
        r.properties, r.seen = values, []
        r.run(0x26cb4, end=0x26d58, registers={arm.UC_ARM_REG_R4:temp, arm.UC_ARM_REG_R8:obj})
        check(r.seen == ["is_earc", "earc_audio"], "unexpected LG fields")
        r.cpu.mem_write(params, bytes(256))
        r.words(params+0x10, model)
        r.words(params+0x20, 1)
        r.cpu.mem_write(params+0x65, b"\1\1")
        r.run(0x28a78, end=0x28abc, registers={arm.UC_ARM_REG_R4:temp, arm.UC_ARM_REG_R5:obj,
                                               arm.UC_ARM_REG_R6:params})
        r.run(0x1c38c, end=0x1c3cc, registers={arm.UC_ARM_REG_R4:params, arm.UC_ARM_REG_R7:0x4d74c})
        adb, speaker = struct.unpack("<II", r.cpu.mem_read(stack+0x98,8))
        check(speaker == 0 and r.block(r.run(0x1a75c, speaker)) is None, "speaker change")
        return adb, bytes.fromhex(r.block(r.run(0x1a72c, adb)))
    return select


def replay_edid():
    evidence = json.loads((HERE.parent / "C5-Multichannel-EDID-evidence.json").read_text())
    folder = INPUTS / "edid"
    name = "libhdmi-conn-protocol.so.1.0.0"
    check(digest((folder/name).read_bytes()) == evidence["softwareSha256"][name],
          "unrecognized HDMI library")
    replay = runpy.run_path(str(HERE.parent / "C5-Multichannel-EDID-replay.py"))
    def read(tag):
        return json.loads((HERE / "build/advertise" / (tag+".json")).read_text())
    baseline = read("hdmi1")
    rows = {}
    for port in (1, 3):
        raw = bytes.fromhex(baseline["ports"][port-1])
        check(digest(raw) == baseline["profile"]["ports"][port-1], "capture mismatch")
        a, b = [rebuild(raw, block, b"") for block in (BUILTIN, BUILTIN_DTS)]
        if port == 3:
            # These captures had an OREI. They establish EDID bytes only.
            for frame, tag in ((a, "fed-opt-arc0"), (b, "fed-opt-arc2"), (b, "fed-opt-arc3")):
                snap = read(tag)
                check(any(x[3] == digest(frame) for x in snap["tv"]["signal"]), "C5 hash")
                if frame == b:
                    check(any(k == "edid" and v[1] == digest(frame) for k, v in
                              snap["fed"]["events"]), "Fedora hash")
        q = propose(port, a, a)
        rows[port] = q.hashes
        selector = Selector(False, BUILTIN.hex())
        change, undo = selector.values(q), selector.values(q, restore=True)
        supplied = layout(q.trial).audio
        test = parser(replay, folder, selector)
        # A payload without is_earc preserves the previous selector. In
        # particular, a successful audio parse can still leave table 19.
        for values, model, expected in [
                ({}, 3, (9, BUILTIN)),
                ({"earc_audio": supplied.hex()}, 4, (19, BUILTIN_DTS)),
                (change, 4, (32, supplied)),
                ({}, 4, (32, supplied)),
                (undo, 3, (9, BUILTIN)),
                ({"is_earc": True}, 3, (32, BUILTIN))]:
            check(test(values, model) == expected, "LG selector, audio bytes or restoration")
        dynamic = Selector(True, BUILTIN.hex())
        check(test(dynamic.values(q), 4) == (32, supplied) and
              test(dynamic.values(q, restore=True), 3) == (32, BUILTIN),
              "dynamic update or restoration")
    return rows


if __name__ == "__main__":
    print(json.dumps(dict(kernel=kernel_replay(), edid=replay_edid())))
