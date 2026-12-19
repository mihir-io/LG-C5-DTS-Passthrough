# Resident C5 audio module

One driver image handles direct ARC, eARC and Optical in the bounded experiments. The [C5 audio decisions](c5_output.h) reuse the [original HDMI code](../../upstream/README.md). The [integration diff](driver.patch) changes how the C5 module records and checks the selected audio endpoint. It adds no driver imports, hooks or firmware offsets. The upstream module and these modifications are covered by the [GPL version 2 license](../../upstream/kmod/LICENSE).

## Output selection

Each matched output stores the decoder and transport in one atomic word. HDMI return accepts LG's original single return mask. Optical requires the single optical mask, an open, started core decoder and an optical event 5 from the same slot. An unsupported output on that slot retires its match. An event from the other transport cannot reuse the old decoder match. Only the original HDMI return logic can accept a provisional event before the first match.

The [supervisor](../supervisor/README.md) checks the actual sound menu and physical transmitter. It distinguishes direct ARC from eARC using LG's receiver and output state. The driver sees the same HDMI return mask for both. The supervisor and source profile limit direct ARC to core. The optical path rejects DTS-HD in the C driver and omits it from the advertised DTS formats.

The original module records only the first five accepted formats. A round trip with two live output changes and four source openings can generate six acceptances. The bounded experiments retain the first 32 accepted status records for verification. Beyond this limit the supervisor cannot certify another lock. A longer-running version will need an event interface independent of the diagnostic log.

## Offline checks

The [C module review](hybrid/AUDIT.md) and [C/Rust comparison](hybrid/README.md) cover a separate offline test program. The hardware-tested module still uses C. The comparison includes Valgrind, Cppcheck and an emulated ARM64 run.

From the repository root on Linux, run

```sh
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unused-function \
  -Iupstream/kmod/target/aud-hal C5-core-offline/resident/rules_test.c \
  -o /tmp/c5-resident-rules
/tmp/c5-resident-rules
```

To reconstruct the tested C sources, copy the pinned upstream kmod tree into a separate build directory. Apply `driver.patch` there with `patch --fuzz=0 -p1`. Place `c5_output.h` next to `target/aud-hal/earc_route.c`. The lab uses the original upstream build script for generation 5.4 and Debian GCC 12.2 for AArch64. The supervisor accepts only the exact tested binary digest. The [v0.1.7 release](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.7) includes the module in the IPK and a separate matching source archive with the upstream build tool. The archive rebuilt the exact module using Debian GCC 12.2.0-14 and binutils 2.40. The repository excludes LG firmware.

See the [hardware checks and limitations](../supervisor/VALIDATION.md). Installing and enabling the audio software through the [control app](../webos/README.md) activates a guarded startup entry. The IPK alone leaves the module unloaded.
