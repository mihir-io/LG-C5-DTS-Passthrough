"""Check C5 mixer and DSP synchronization in the pinned, local kernel image."""
from struct import unpack_from

from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN
from firmware import check
from target import verify

# These are offsets into the saved, unmodified file, never a device interface.
# The two control-write paths enter the same dispatcher. Native reads take
# the read side of that same card semaphore.
FLOW = {
    0xd15d10:"add x0, x19, #0x4a0", 0xd15d14:"adrp x1, #0x17e2000", 0xd15d18:"add x1, x1, #0xd48",
    0xd19868:"mov w0, #0x5512", 0xd1986c:"movk w0, #0xc4c8, lsl #16",
    0xd19874:"b.eq #0xd19e60", 0xd19878:"add w0, w0, #1",
    0xd19e88:"add x21, x23, #0x4a0", 0xd19e90:"bl #0x10003d0", 0xd19e9c:"bl #0xd17a84",
    0xd19ea8:"bl #0x86e34", 0xd17b1c:"ldr x2, [x0, #0x60]", 0xd17b20:"blr x2",
    0xd198b0:"add x22, x20, #0x4a0", 0xd198b8:"bl #0x10004b0", 0xd198c8:"bl #0xd17b50",
    0xd198d4:"bl #0x86d80", 0xd1a5d8:"add x25, x24, #0x4a0", 0xd1a5e0:"bl #0x10004b0",
    0xd1a5f0:"bl #0xd17b50", 0xd1a5fc:"bl #0x86d80", 0xd17b84:"bl #0xd173b0",
    0xd17c20:"ldr x2, [x0, #0x68]", 0xd17c24:"blr x2",

    # Allocation and stop take the same ADEC mutex. Output type and mute
    # take the same output mutex. The property-file lock is different.
    0xc46150:"adrp x25, #0x226f000", 0xc46180:"add x21, x25, #0x618",
    0xc461c8:"add x0, x21, #0x18", 0xc461d0:"bl #0xfff920", 0xc46298:"bl #0xc1f350",
    0xc1f4d8:"adrp x1, #0x17b9000", 0xc1f4dc:"add x1, x1, #0x268", 0xc1f4e0:"bl #0xc06e44",
    0xc4637c:"add x0, x21, #0x18", 0xc46380:"bl #0xffe760",
    0xc46be4:"adrp x22, #0x226f000", 0xc46c14:"add x21, x22, #0x618",
    0xc46c44:"add x0, x21, #0x18", 0xc46c48:"bl #0xfff920", 0xc46da8:"bl #0xffe760",
    0xc5291c:"adrp x21, #0x226f000", 0xc52964:"add x20, x21, #0x9a0",
    0xc529ec:"add x0, x20, #8", 0xc529f0:"bl #0xfff920", 0xc52a1c:"bl #0xffe760",
    0xc540e4:"adrp x23, #0x226f000", 0xc54114:"add x22, x23, #0x9a0",
    0xc54170:"add x0, x22, #8", 0xc54174:"bl #0xfff920", 0xc5426c:"bl #0xffe760",
    0xc080c8:"bl #0xc10e10", 0xc10e20:"adrp x21, #0x2268000", 0xc10e24:"add x21, x21, #0x7a0",
    0xc10e30:"add x0, x21, #0x140", 0xc10e48:"bl #0xfff890",
    0xc0f6ac:"adrp x21, #0x2268000", 0xc0f6bc:"add x21, x21, #0x7a0",
    0xc0f764:"add x0, x21, #0x140", 0xc0f768:"bl #0xffe760",

    # sndout queries underflow but prints the same mute word as control 81.
    0xc49000:"adrp x3, #0x25a2000", 0xc49004:"add x3, x3, #0x368",
    0xc49008:"add x0, x3, #0xe8", 0xc49018:"ldrsw x2, [x0], #0xc",
    0xc5093c:"adrp x20, #0x25a2000", 0xc50940:"add x20, x20, #0x368",
    0xc50a6c:"adrp x25, #0x17c2000", 0xc50a70:"add x25, x25, #0x610",
    0xc51008:"mov w0, #0x20", 0xc5100c:"bl #0xc4d5e0",
    0xc510a4:"ldr w2, [x20, #0x124]", 0xc510a8:"mov x1, x25", 0xc510b0:"bl #0x22b3d4",
    0xc5115c:"bl #0xc2cef0", 0xc2cf10:"adrp x1, #0x17bb000", 0xc2cf18:"add x1, x1, #0xd98",
    0xc2cf1c:"bl #0xc06e44", 0xc06f0c:"bl #0xc06450", 0xc06500:"bl #0xfff920",
    0xc06520:"bl #0xffe760", 0xc06584:"bl #0xc06330", 0xc065e0:"bl #0x1000dc0",
    0xc54138:"ldp x20, x24, [x19, #0x48]", 0xc54190:"str w24, [x19, #0xe8]",
    0xc542ec:"bl #0xc2c060", 0xc2c090:"bl #0xc06c20", 0xc06d50:"bl #0xc06330",
    0xc2c094:"strb w20, [x19, #0x38]", 0xc2c214:"mov w0, #0", 0xc2c218:"bl #0xc6e510",
    0xc2c21c:"b #0xc2c1f8", 0xc2c200:"bl #0xc2c060",
    0xc46abc:"mov w0, #0", 0xc46ac0:"bl #0xc46640", 0xc46ac8:"mov w0, #1", 0xc46acc:"bl #0xc46640",
}

EXPORTS = {"down_read":(0x1897ee8,0x10003d0), "down_write":(0x1897f30,0x10004b0),
           "up_read":(0x18a3030,0x86e34), "up_write":(0x18a303c,0x86d80),
           "mutex_lock":(0x189e0a4,0xfff920), "mutex_unlock":(0x189e0e0,0xffe760),
           "snd_ctl_find_id":(0x18a15f0,0xd173b0)}


def audit(image, mod):
    result = verify(image, mod)
    def relative(at):
        return at + unpack_from("<i", image, at)[0]
    for title, (pos, target) in EXPORTS.items():
        check(image.startswith(title.encode()+b"\0", relative(pos)) and
              relative(pos-4) == target, title)
    for at, value in {0x17e2d48:b"&card->controls_rwsem", 0x17c2610:b"Mute=%d\n",
                      0x17b9268:b"decoder-uid", 0x17bbd98:b"underflow-count",
                      0x17bbae8:br"mute-output=%d\mute-input=%d"}.items():
        check(image.startswith(value+b"\0", at), "driver format changed")
    md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
    for loc, expected in FLOW.items():
        op = next(md.disasm(image[loc:loc+4], loc))
        check(op.mnemonic+" "+op.op_str == expected, "audio instruction %x" % loc)
    check(0xe8 + 5*12 == 0x124, "cache layout")
    return dict(build=result["build_id"], instructions=len(FLOW), exports=len(EXPORTS),
                cache_alias=True, card_writes_exclusive=True, hardware_mute_readback=False)


def replay_waits():
    # Drive the old two-worker lab on BOTH decoder indices. Only the inner
    # LG code runs here. Outer ALSA serialization is checked above.
    from validate_timeout import TimeoutTests, STATE
    from driver_transport import WAIT_SHORT
    TimeoutTests.setUpClass()
    tests = TimeoutTests("test_05_startup")
    rows = []
    for index in (0, 1):
        for key in ("decoder-uid", "mode"):
            for short in (True, False):
                p = tests.make(index)
                m = p.m
                m.w(WAIT_SHORT, int(short), 1)
                seen = []
                def lose(driver, uid, prop):
                    if (driver.slot == STATE and driver.starting and
                            driver.timer == driver.startup_timer and prop == key):
                        def held(addr):
                            return sum((name=="lock") - (name=="unlock")
                                       for name, args in driver.calls if args[0] == addr)
                        seen.append([held(a) for a in (0x2268538, 0x226f630, 0x226f9a8)])
                        driver.no_reply.add((uid, prop))
                m.fault_at_query = lose
                p.on_trip = lambda s: m.no_reply.clear()
                allocation = key == "decoder-uid"
                tests.expect(p, "unresolved" if allocation else "local_stop")
                check(seen == [[0, int(allocation), 0]], "unexpected locks during query")
                check(("stop" in p.actions) != allocation and p.cut_at is not None,
                      "unsafe standby decision")
                if allocation:
                    check(p.recovery_reasons == ["allocation-unverified"], "unconfirmed identity")
                check(p.original_wake - p.cut_at == (80000 if short else 4980000),
                      "wrong original wait")
                rows.append(dict(index=index, lost=key, wait_ms=100 if short else 5000,
                                 ticket_lock=False, adec_mutex=allocation, output_mutex=False,
                                 source_cut_in_model=True, stop_verified_in_model=p.recovered,
                                 remaining_wait_us=p.original_wake-p.cut_at))
    return rows
