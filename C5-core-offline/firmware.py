"""Offline import of the two exact C5 inputs. Nothing accesses a device."""
from pathlib import Path
from hashlib import sha256
import struct

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
IMAGE = "49859c6561689f7fb62d683eed77c9e0d415b8a62fbf6b374626a2a1d5e44f94"
MODULE = "336a705f06d443f77ff7b4a2d469b346c806592c9d8ad3a6d5e961e0c81cbe50"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def lz4block(src, limit):
    """Decode one independent LZ4 block, bounding both input and output."""
    i = 0
    out = bytearray()

    def length(n):
        nonlocal i
        if n == 15:
            while True:
                check(i < len(src), "short extension")
                v = src[i]
                i += 1
                n += v
                if v < 255:
                    break
        return n

    while i < len(src):
        token = src[i]
        i += 1
        count = length(token >> 4)
        check(i + count <= len(src) and len(out) + count <= limit, "literal")
        out.extend(src[i:i+count])
        i += count
        if i == len(src):
            break
        check(i + 2 <= len(src), "short offset")
        offset = src[i] + 256 * src[i+1]
        i += 2
        count = length(token & 15) + 4
        check(0 < offset <= len(out) and len(out)+count <= limit, "LZ4 distance")
        start = len(out) - offset
        while count:
            step = min(count, len(out)-start)
            out.extend(out[start:start+step])
            count -= step
    check(len(out) == limit, "short block")
    return out


def decode(slot):
    check(len(slot) == 52428800 and slot[:4] == b"LZ4P", "slot size or magic")
    size, packed, block, count, mode = struct.unpack_from("<5I", slot, 4)
    check((size, packed, block, count, mode) == (36846080, 21124053, 262144, 141, 1), "wrong LZ4P header")
    lens = struct.unpack_from("<141I", slot, 32)
    pos = 32 + 4*count
    check(pos + sum(lens) == packed, "LZ4P table")
    out = bytearray()
    for n in lens:
        out.extend(lz4block(slot[pos:pos+n], min(size-len(out), block)))
        pos += n
    check(sha256(out).hexdigest() == IMAGE, "unrecognized kernel")
    return out


def load():
    image = (INPUTS/"kernel.bin").read_bytes()
    module = (INPUTS/"stock-module.ko").read_bytes()
    check(sha256(image).hexdigest() == IMAGE, "C5 image mismatch")
    check(sha256(module).hexdigest() == MODULE, "C5 stock module mismatch")
    return image, module


if __name__ == "__main__":
    # Local capture format is the 25,232-byte reference module followed by
    # the original compressed slot. Export just the two verified analysis inputs.
    data = (INPUTS/"capture.bin").read_bytes()
    mod = data[:25232]
    check(sha256(mod).hexdigest() == MODULE, "module mismatch")
    raw = decode(data[25232:])
    for name, payload in (("kernel.bin", raw), ("stock-module.ko", mod)):
        target = INPUTS/name
        if target.exists():
            check(target.read_bytes() == payload, "different file at " + name)
        else:
            with target.open("xb") as f:
                f.write(payload)
        print(name, len(payload), sha256(payload).hexdigest())
