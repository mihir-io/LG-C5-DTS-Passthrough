# DTS core on the optical output

This directory preserves the first Optical-only experiment for comparison. The supervisor now uses the [resident driver](../resident/README.md) for all three outputs. The original experiment replaced the audio decisions in [earc_probe.h](earc_probe.h) during the build of the [pinned upstream module](../../upstream/README.md). The file is a modified version of the upstream header under [GPL version 2](../../upstream/kmod/LICENSE).

The original rule recognizes the HDMI return mask 0x20 and output number 3. Replaying LG's OPTIC mixer with one output at a time selected mask 0x02. The firmware's output table labels index 2 OPTIC. The test rule requires the exact optical mask, decoder 0 or 1 open and started on DTS core, and an optical event 5 on that same decoder. It does not accept DTS-HD, combined masks, application leases, or an event that arrives before a match. The input fixture is 48 kHz core only.

## Offline test

From the repository root on Linux, run

```sh
cc -std=c11 -O2 -Wall -Wextra -Werror -Wno-unused-function \
   -Iupstream/kmod/target/aud-hal C5-core-offline/optical/rules_test.c \
   -o /tmp/c5-optical-rules
/tmp/c5-optical-rules
```

For the separate driver build, use a private copy of the upstream kmod source at revision `4b9600967c06296179ea2e01d4531a0b77dd633c`. Substitute this header for `target/aud-hal/earc_probe.h` in that copy. The tested compiler is Debian GCC 12.2 for AArch64. The module is built separately from the Rust crate. No compiled module or LG firmware is distributed.

The [supervisor](../supervisor/README.md) now pins the shared driver digest. The lab uses an independent sound output guard, model and driver guards, a known eARC route for restoration and a controlled HDMI source. See the [validation notes](../supervisor/VALIDATION.md) for measurements and limitations. This fixture is unsuitable for unattended use.
