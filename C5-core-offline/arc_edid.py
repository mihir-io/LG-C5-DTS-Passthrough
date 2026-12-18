"""C5 HDMI source proposals for a single regular ARC trial. Offline only."""
from dataclasses import dataclass
from hashlib import sha256

from firmware import check

# CTA coding types. Narrow the new DTS SAD to 6 channels, 48 kHz and 1536 kb/s.
PCM, AC3, DTS, EAC3, DTS_HD, MAT = 1, 2, 7, 10, 11, 12
CORE = bytes.fromhex("3d04c0")
BUILTIN = bytes.fromhex("2c095707150750570701670407")
BUILTIN_DTS = bytes.fromhex("320957071507505707013d1ec05f7e07670407")


def digest(data):
    return sha256(data).hexdigest()


def coding(sad):
    return sad[0] >> 3


def descriptors(block):
    check(block and block[0] >> 5 == 1 and len(block) == (block[0] & 31) + 1
          and 4 <= len(block) <= 19 and len(block) % 3 == 1, "C5 audio block length")
    items = tuple(block[p:p+3] for p in range(1, len(block), 3))
    check(all(0 < coding(x) < 16 and 0 < x[1] < 128 for x in items), "invalid SAD")
    return items


def core_block(stock):
    """Keep the stock PCM and Dolby Digital descriptions byte-for-byte.
    An ARC-only source should never see the eARC high-rate formats here.
    """
    items = descriptors(stock)
    ids = [coding(s) for s in items]
    check(len(set(ids)) == len(ids) and set(ids) <= {PCM, AC3, EAC3, MAT}
          and ids[:2] == [PCM, AC3], "unrecognized ARC stock formats")
    check(items[0][0] == 0x09 and items[0][1] & 4 and items[0][2] & 1,
          "need stereo 48 kHz 16-bit PCM")
    check(items[1][0] == 0x15 and items[1][1] & 4 and items[1][2] >= 56,
          "need AC-3 5.1 at 48 kHz and 448 kb/s")
    payload = b"".join(s for s in items if coding(s) != MAT) + CORE
    return bytes([0x20 + len(payload)]) + payload


@dataclass(frozen=True)
class Layout:
    offset: int
    blocks: tuple
    audio: bytes
    speaker: bytes


def layout(data):
    check(isinstance(data, bytes) and len(data) in (256, 512) and
          data[:8] == bytes.fromhex("00ffffffffffff00") and
          len(data) == 128 * (1 + data[126]), "EDID header or size")
    check(all(sum(data[i:i+128]) % 256 == 0 for i in range(0, len(data), 128)),
          "EDID checksum")
    offsets = [i for i in range(128, len(data), 128) if data[i] == 2]
    check(len(offsets) == 1, "ambiguous CTA extension")
    off = offsets[0]
    ext = data[off:off+128]
    # This C5 keeps its timings in other blocks. Never shift a detailed timing.
    check(ext[1] == 3 and 4 < ext[2] <= 127 and not any(ext[ext[2]:127]),
          "unexpected timings or CTA revision")
    pos = 4
    blocks = []
    while pos < ext[2]:
        end = pos + 1 + (ext[pos] & 31)
        check(end <= ext[2] and ext[pos] & 31, "bad CTA boundary")
        blocks.append(ext[pos:end])
        pos = end
    audio = [b for b in blocks if b[0] >> 5 == 1]
    speaker = [b for b in blocks if b[0] >> 5 == 4]
    check(len(audio) == 1 and len(speaker) <= 1 and all(len(b) == 4 for b in speaker),
          "ambiguous audio or speaker layout")
    descriptors(audio[0])
    return Layout(off, tuple(blocks), audio[0], speaker[0] if speaker else b"")


def rebuild(data, audio, speaker):
    """Model the CTA writer locally, including LG's built-in no-speaker table."""
    original = layout(data)
    descriptors(audio)
    check(speaker == b"" or len(speaker) == 4 and speaker[0] == 0x83, "speaker block")
    buf = bytearray()
    for block in original.blocks:
        if block == original.audio:
            buf.extend(audio)
            if not original.speaker:
                buf.extend(speaker)
        elif block == original.speaker:
            buf.extend(speaker)
        else:
            buf.extend(block)
    check(len(buf) <= 123, "insufficient CTA space")
    off = original.offset
    ext = (data[off:off+2] + bytes((4+len(buf), data[off+3])) + buf).ljust(127, b"\0")
    result = data[:off] + ext + bytes([-sum(ext) % 256]) + data[off+128:]
    parsed = layout(result)
    check((parsed.audio, parsed.speaker) == (audio, speaker), "CTA readback")
    return result


@dataclass(frozen=True)
class Proposal:
    port: int
    stock: bytes
    trial: bytes

    @property
    def hashes(self):
        return digest(self.stock), digest(self.trial)


def propose(port, tv, source):
    """Require independent source and C5 agreement before deriving a change."""
    check(port in (1, 3) and tv == source, "wrong input or source EDID mismatch")
    stock = layout(tv)
    # Cross-check the physical address of LG's HDMI VSDB. The OREI/Yamaha
    # return link is always excluded, even for a valid-looking audio block.
    vsdb = [b for b in stock.blocks if b[0] >> 5 == 3 and b[1:4] == b"\x03\x0c\x00"]
    check(len(vsdb) == 1 and vsdb[0][4:6] == bytes([port << 4, 0]), "wrong physical port")
    trial = rebuild(tv, core_block(stock.audio), stock.speaker)
    check(rebuild(trial, stock.audio, stock.speaker) == tv, "nonreversible CTA proposal")
    return Proposal(port, tv, trial)


@dataclass(frozen=True)
class Selector:
    """Original LG per-input properties, including a possibly dormant block.

    A built-in table can mask the string. Its visible EDID cannot recover
    that string, so require separate readback before proposing a change.
    """
    dynamic: bool
    stored: str

    def values(self, plan, restore=False):
        check(type(self.dynamic) is bool and type(self.stored) is str, "unknown original selector")
        original = layout(plan.stock)
        if self.dynamic:
            check(self.stored == original.audio.hex(), "dynamic profile mismatch")
        else:
            check(original.audio == BUILTIN and not original.speaker, "unknown built-in table")
            if self.stored:
                dormant = bytes.fromhex(self.stored)
                descriptors(dormant)
                check(self.stored == dormant.hex(), "dormant audio string")
        result = {"earc_audio": self.stored if restore else layout(plan.trial).audio.hex(),
                  "hpd_reset": True}
        if not self.dynamic:
            result["is_earc"] = not restore
        return result
