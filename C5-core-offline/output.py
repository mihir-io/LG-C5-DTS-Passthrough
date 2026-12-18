"""C5 eARC status replay. All memory banks below are local Unicorn fixtures."""
from dataclasses import dataclass
from enum import IntEnum
import struct

from firmware import check
from lg_audio import (C5, CALLBACK, HAL, SINK, STATUS, RUN_NESTED, STUBS, TRACKED)
from policy import Policy, STATE, MEM, words

CONTEXT = """output epoch adec uid decoder_uid sink bound_sink flags sequence
prior_sequence observed_ms now""".split()
REPORT = "disposition finding captured format channels hz acmod".split()
META, DATA, RESPONSE = (MEM + p for p in (1024, 1280, 1408))


class Disposition(IntEnum):
    FORWARD_CONTROL, UNRELATED, DISCARD, ABORT_AND_RESTORE, WAIT_MUTED = range(5)


class Finding(IntEnum):
    CONTROL, OTHER_OUTPUT, LATE, BAD_LENGTH, WRONG_SESSION, STALE, LOST_GUARDS, \
        BAD_TRANSPORT, PCM_FALLBACK, DIFFERENT_CODEC, UNASSIGNED, UNTYPED, NO_PROGRESS, \
        DTS_CORE_CANDIDATE, EARLY_CORE, CONFLICT = range(16)


def payload(kind, channels=2, hz=48000, acmod=2):
    return struct.pack("<4I", kind, channels, hz, acmod)


class OutputPolicy(Policy):
    def report(self, raw, *, output=3, epoch=0, adec=0, uid=0, decoder_uid=0,
               sink=0, bound_sink=0, flags=0, sequence=0, prior_sequence=0,
               observed_ms=0, now=0):
        ctx = locals()
        check(type(raw) is bytes and all(type(ctx[k]) is int and 0<=ctx[k]<=0xffffffff
                                        for k in CONTEXT), "invalid status envelope")
        packed = struct.pack("<12I", *(ctx[k] for k in CONTEXT))
        self.vm.mem_write(META, packed)
        # Even a malformed record cannot enlarge the ARM64 scratch buffer.
        self.vm.mem_write(DATA, raw[:16].ljust(16,b"\x00"))
        self.vm.mem_write(RESPONSE, b"\xff" * (4*len(REPORT)))
        ret = self._run("c5_report", STATE, META, DATA, min(len(raw),17), RESPONSE)
        result = words(self.vm, RESPONSE, REPORT)
        check(result["disposition"] == ret, "C5 status decision mismatch")
        result["disposition"] = Disposition(ret)
        result["finding"] = Finding(result["finding"])
        return result


@dataclass(frozen=True)
class Observation:
    """A complete callback in a single emulated CPU, without physical readback."""
    number: int
    event: tuple
    cached: tuple
    calls: tuple
    before: int
    after: int
    hal_format: int
    hal_rate: int
    channel_status: tuple
    mute: tuple

    def control_result(self, expected_number):
        # For stock reference calibration only. The mirrored write targets
        # originate from the same function and are not independent hardware.
        kind, channels, rate, _ = self.event
        expected = int(kind != 0)
        if (self.number != expected_number or kind not in range(5) or
                self.cached[:3] != (kind,channels,rate) or
                self.after != self.before + 1 or
                self.calls != (("earc_mute",1), ("earc_channels",channels,self.cached[3]),
                               ("earc_format",expected,rate), ("earc_mute",0),
                               ("earc_finish",0)) or
                (self.hal_format,self.hal_rate) != (expected,rate) or
                self.channel_status != (expected,)*3 or self.mute != (0,0,0)):
            return "unconfirmed"
        return "non-PCM request" if expected else "PCM request"


# Offsets within the pinned image's local data and synthetic, disconnected banks.
CTX, CFG = 0x25A2978, 0x2270A58
BANKS = {8:0x30A0000, 0x18:0x30B0000, 0x28:0x30C0000, 0x30:0x30D0000}
OUTPUT_FUNCS = (HAL, 0xC6E510, 0xC6E684, 0xC6DD90)


class OutputC5(C5):
    """Exercise original channel, format, mute and finish paths for known controls."""
    nested = RUN_NESTED.union(OUTPUT_FUNCS, (0xC6CD90,0xC6CE44,0xC6D3B0))
    tracked = {**TRACKED, **{addr:STUBS[addr] for addr in OUTPUT_FUNCS}}
    stubs = {**STUBS, 0xC6D1D0:"peripheral_wait", 0xB8A40:"simulated_timer"}

    def reset(self, *args, **kwargs):
        super().reset(*args, **kwargs)
        self.u.mem_write(CTX, bytes(0x50))
        self.u.mem_write(CFG, bytes(0x74))
        for offset, bank in BANKS.items():
            self.u.mem_write(bank, bytes(0x1000))
            self.w(CTX+offset, bank, 8)
        self.w(SINK+0x44,0xffffffff)
        self.callback_count = self.format_count = 0
        self.guarded = False

    def callback(self, event):
        # Route even compatibility calls through the envelope policy.
        _, seen = self.dispatch(payload(event))
        return seen.cached[0] if seen else None

    def mute_words(self):
        return tuple(self.r(x)>>18 & 1 for x in (CTX+0x40,BANKS[24]+0x20,BANKS[40]+0x10))

    def hold(self):
        # Original C5 mute routine. In this CPU its write targets are byte
        # arrays. No matching release operation is exposed to Guard.
        self.guarded = True
        self.run(0xC6E510,1)
        check(self.mute_words()==(1,1,1),"mute requests disagree")

    def format_words(self):
        return (self.r(CTX+0x44), self.r(CFG+0x68),
                tuple(self.r(x)>>1 & 1 for x in (CTX+0x38,BANKS[24]+0x10,BANKS[40])))

    def dispatch(self, raw, **envelope):
        check(isinstance(self.policy, OutputPolicy), "missing status policy")
        envelope.setdefault("output", self.r(SINK+0x2c))
        report = self.policy.report(raw, **envelope)
        if report["disposition"] != Disposition.FORWARD_CONTROL:
            return report, None
        # A policy reset alone can never return a guarded CPU to stock callbacks.
        if self.guarded:
            rejected = dict.fromkeys(REPORT,0)
            rejected.update(disposition=Disposition.DISCARD, finding=Finding.LATE)
            return rejected, None
        check(len(raw)==16 and report["format"] <= 4 and self.r(SINK+0x2c)==3,
              "unexpected stock dispatch")
        self.u.mem_write(STATUS, raw)
        mark = len(self.calls)
        self.callback_count += 1
        before = self.format_count
        check(self.run(CALLBACK,STATUS,len(raw),SINK)==0, "stock callback failed")
        calls = []
        for name,args in self.calls[mark:]:
            if name in ("earc_mute","earc_finish"):
                calls.append((name,args[0]))
            if name in ("earc_format","earc_channels"):
                calls.append((name,args[0],args[1]))
            if name=="earc_format":
                self.format_count += 1
        return report, Observation(
            self.callback_count, struct.unpack("<4I",raw),
            tuple(self.r(SINK+0x44+4*i) for i in range(4)), tuple(calls),
            before, self.format_count, *self.format_words(), self.mute_words())
