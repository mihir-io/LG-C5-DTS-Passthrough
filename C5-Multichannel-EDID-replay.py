"""Offline-only checks for the C5 33.31.69 audio EDID investigation.

Run with Python, pyelftools 0.32 and Unicorn 2.1.4. Pass the directory
containing the three private ELF files in FILES. No TV access or file writes.
All instruction positions below are local to the matched ELF in Unicorn.
"""
import hashlib
import io
import json
import struct
import sys
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_HOOK_CODE
from unicorn import arm_const as arm

FILES = (
    "libhdmi-conn-protocol.so.1.0.0",
    "extinput-integration",
    "libluna-service2++.so.3.21.2",
)
SHA256 = (
    "3ead7e6c1595f06dcf35b281953bfc6b48c3a89e7bbfe0580b8e1f3d76d62b0c",
    "61c0e50f5ac2a61227f8d4c0c2a3dd1082c1fddfdcce0b6cb9cf47da7b6dd91d",
    "28962e75d868a43aff031e94ebc5b5dfa2fe776f682a19b6330df9fe0946e116",
)
SP, STOP = 0x300000, 0x200000
A, B, C, D = arm.UC_ARM_REG_R0, arm.UC_ARM_REG_R1, arm.UC_ARM_REG_R2, arm.UC_ARM_REG_R3


class Replay:
    """Small Thumb test fixture. No external functions run on the host."""

    def __init__(self, folder, index):
        data = (folder / FILES[index]).read_bytes()
        if hashlib.sha256(data).hexdigest() != SHA256[index]:
            raise ValueError(f"Unexpected build of {FILES[index]}")
        elf = ELFFile(io.BytesIO(data))
        cpu = self.cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        cpu.mem_map(0, 0x400000)
        for seg in elf.iter_segments():
            if seg["p_type"] == "PT_LOAD":
                cpu.mem_write(seg["p_vaddr"], seg.data())

        # Only internal data references and PLT calls used in these tests.
        syms = elf.get_section_by_name(".dynsym")
        self.symbols = {s.name: s["st_value"] for s in syms.iter_symbols() if s.name and s["st_value"]}
        for rel in elf.get_section_by_name(".rel.dyn").iter_relocations():
            # With image base zero, relative relocations already contain their addends.
            if not rel["r_info_sym"]:
                continue
            name = syms.get_symbol(rel["r_info_sym"]).name
            if name in self.symbols:
                self.words(rel["r_offset"], self.symbols[name])
        self.plt = {}
        section = elf.get_section_by_name(".plt")
        addr = section["sh_addr"] + 20
        for rel in elf.get_section_by_name(".rel.plt").iter_relocations():
            name = syms.get_symbol(rel["r_info_sym"]).name
            if cpu.mem_read(addr, 4) == bytes.fromhex("7847fde7"):
                self.plt[addr] = name
                addr += 4
            assert cpu.mem_read(addr + 2, 2) == bytes.fromhex("8fe2")
            self.plt[addr] = name
            addr += 12
        assert addr == section["sh_addr"] + section["sh_size"]
        self.exits = {}
        self.stubs = {}
        cpu.hook_add(UC_HOOK_CODE, self.step)

    def words(self, addr, *values):
        self.cpu.mem_write(addr, struct.pack("<" + "I" * len(values), *values))

    def string(self, obj, storage, text):
        self.words(obj, storage, len(text), len(text))
        self.cpu.mem_write(storage, text.encode("ascii") + b"\0")

    def step(self, cpu, pc, size, context):
        if pc in self.exits:
            self.outcome = self.exits[pc]
            cpu.emu_stop()
            return
        if pc in self.stubs:
            cpu.reg_write(A, self.stubs[pc])
        elif pc in self.plt:
            name = self.plt[pc]
            a, b, c = map(cpu.reg_read, (A, B, C))
            if name == "memset":
                cpu.mem_write(a, bytes([b & 255]) * c)
            elif name == "memcpy":
                cpu.mem_write(a, bytes(cpu.mem_read(b, c)))
            elif name == "memcmp":
                # Only equality is tested by these branches.
                cpu.reg_write(A, int(cpu.mem_read(a, c) != cpu.mem_read(b, c)))
            elif name == "__aeabi_uidivmod":
                cpu.reg_write(A, a // b)
                cpu.reg_write(B, a % b)
            elif name in self.symbols:
                cpu.reg_write(arm.UC_ARM_REG_PC, self.symbols[name] | 1)
                return
            else:
                raise ValueError(f"Unexpected external call to {name}")
        else:
            return
        cpu.reg_write(arm.UC_ARM_REG_PC, cpu.reg_read(arm.UC_ARM_REG_LR))

    def run(self, start, *args, end=STOP, registers=None):
        self.outcome = None
        cpu = self.cpu
        for reg in range(A, arm.UC_ARM_REG_R12 + 1):
            cpu.reg_write(reg, 0)
        cpu.reg_write(arm.UC_ARM_REG_SP, SP)
        cpu.reg_write(arm.UC_ARM_REG_LR, STOP | 1)
        for reg, value in zip((A, B, C, D), args):
            cpu.reg_write(reg, value)
        for reg, value in (registers or {}).items():
            cpu.reg_write(reg, value)
        cpu.emu_start(start | 1, end, count=10000)
        assert cpu.reg_read(arm.UC_ARM_REG_PC) == end or self.outcome is not None
        return self.outcome if self.outcome is not None else cpu.reg_read(A)

    def block(self, address):
        if not address:
            return None
        length = self.cpu.mem_read(address, 1)[0] & 31
        return self.cpu.mem_read(address, length + 1).hex()


def audio_blocks(folder, cases):
    r = Replay(folder, 0)
    r.words(0x50688, 2025)
    obj, src, params = 0x140000, 0x141000, 0x142000
    for case in cases:
        r.cpu.mem_write(params, bytes(256))
        for text, offset, limit in [(case["supplied"], 0x68, 19), ("835f0000", 0x7C, 4)]:
            r.string(obj, src, text)
            assert r.run(0x28298, obj, params + offset, limit) == len(text) // 2
        dynamic = bytes([case["dynamic"]])
        r.cpu.mem_write(params + 0x67, dynamic)
        r.cpu.mem_write(params + 0x7B, dynamic)
        r.words(params + 0x10, case["modelEnum"])
        r.words(params + 0x20, 1)
        r.cpu.mem_write(params + 0x65, b"\x01\x01")
        # Only the audio portion of GetEDIDTable, then the two block lookups.
        r.run(0x1C38C, end=0x1C3CC, registers={
            arm.UC_ARM_REG_R4: params, arm.UC_ARM_REG_R7: 0x4D74C
        })
        audio, speaker = struct.unpack("<II", r.cpu.mem_read(SP + 0x98, 8))
        assert (audio, speaker) == (case["audioType"], case["speakerType"])
        assert r.block(r.run(0x1A72C, audio)) == case["adb"], case
        assert r.block(r.run(0x1A75C, speaker)) == case["sadb"]


def decisions(folder, tests):
    r = Replay(folder, 1)
    before, after = 0x191000, SP + 0xC8
    r.exits = {0x6451A: "different", 0x649E6: "same"}
    for case in tests["intake"]:
        for i, (base, key) in enumerate([(before, "old"), (after, "new")]):
            r.words(base, 1)
            fields = [case[key], "835f0000", "hdmi", "external_arc"]
            for j, text in enumerate(fields):
                r.string(base + 4 + 24 * j, 0x1B0000 + 4096 * i + 256 * j, text)
            r.words(base + 0x64, case["port"])
        assert r.run(0x644F6, registers={arm.UC_ARM_REG_R11: before + 0x68}) == case["result"]

    # A single known port. Stop before dispatch to the input manager.
    cache, device = 0x16A000, 0x16B000
    r.stubs = {0x659C8: cache, 0x79DF8: 0x17F000}
    r.exits = {0x60AA8: "request", 0x610D0: "skip", 0x61246: "unknown port"}
    for case in tests["requests"]:
        port = case["port"]
        r.words(0xE7F14, 0x161000, 1)
        r.words(0x161000, 0x162000)
        r.words(0x162000, 0x163000)
        r.words(0x163000, 0, port)
        r.words(device + 0x64, port)
        r.words(device, 1)
        r.words(cache, case["oldType"])
        r.string(device + 4, 0x170000, case["incoming"])
        r.string(device + 0x1C, 0x171000, case["newSADB"])
        r.string(cache + 4, 0x172000, case["cached"])
        r.string(cache + 0x1C, 0x173000, case["oldSADB"])
        assert r.run(0x6099C, 0x178000, device, case["reqType"], 0) == case["decision"]


def subscription_branches(folder, tests):
    r = Replay(folder, 1)
    r.exits = {0x8723E: "alreadyHasToken", 0x87278: "wouldCallLS", 0x87306: "noHandle"}
    for case in tests["subscription"]:
        r.words(0x155010, int(case["handlePresent"]), 15 if case["tokenNonzero"] else 0)
        assert r.run(0x87232, registers={arm.UC_ARM_REG_R5: 0x155000}) == case["decision"]
    r.exits = {0x87958: "processPayload", 0x877E6: "returnFalse"}
    r.stubs = {0x79DF8: 0x17F000}
    for status, expected in enumerate(tests["callbackForFalseTrue"]):
        assert r.run(0x87918, registers={arm.UC_ARM_REG_R9: status}) == expected
    r = Replay(folder, 2)
    r.exits = {0x5C30: "registerInCatalog", 0x5BFE: "internalListOnly"}
    for case in tests["cppSubscription"]:
        r.words(0x158014, case["keyLength"])
        r.words(SP + 0x14, 0)
        assert r.run(0x5BF0, registers={arm.UC_ARM_REG_R5: 0x158000}) == case["afterRegistration"]


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Use Python without -O. Pass one directory containing the three local ELF files.")
    folder = Path(sys.argv[1])
    evidence = Path(__file__).with_name("C5-Multichannel-EDID-evidence.json")
    tests = json.loads(evidence.read_text(encoding="utf-8"))["offline"]["results"]
    assert [len(tests[k]) for k in ("selection", "intake", "requests", "subscription",
                                   "callbackForFalseTrue", "cppSubscription")] == [16, 24, 32, 3, 2, 2]
    audio_blocks(folder, tests["selection"])
    decisions(folder, tests)
    subscription_branches(folder, tests)
    print("Verified 16 audio block cases, 24 intake comparisons, 32 update choices and 7 messaging branches.")
