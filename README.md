# LG C5 DTS passthrough

Experimental, firmware-specific work on HDMI audio for an LG C5. The project has tested DTS core over Optical, ARC and eARC, and DTS-HD MA over eARC. The [webOS app](C5-core-offline/webos/README.md) has been packaged and launched on the reference C5. Automatic startup currently requires eARC. The [0.1.3 app test](C5-core-offline/supervisor/MANAGEMENT.md#activation-through-the-app-on-the-c5) verified both formats over eARC, restored `TrueHD` and removed the audio software. HDMI profile refresh and safe driver release needed assistance.

* [Rust supervisor](C5-core-offline/supervisor/README.md) and [validation notes](C5-core-offline/supervisor/VALIDATION.md)
* [Upstream C audio module and attribution](upstream/README.md)
* [Resident C5 audio policy for Optical and HDMI return](C5-core-offline/resident/README.md)
* [C module review](C5-core-offline/resident/hybrid/AUDIT.md) and [offline C/Rust comparison](C5-core-offline/resident/hybrid/README.md)
* [Temporary HDMI information badges](C5-core-offline/badges/README.md)
* [Earlier isolated Optical experiment](C5-core-offline/optical/README.md)
* [C test components](C5-core-offline) include earlier audio interface and watchdog experiments. The active C5 setup uses one Rust binary with independent guard processes and the separately built C audio module.

Run `cargo test --locked` from the supervisor directory on Linux. The tests bundled with the crate use no live devices. The original Python implementation, laptop test scripts and raw lab captures remain local for comparison. No Python runtime is required on the TV.

Do not run live experiments on another TV or software build. They can interrupt audio and video. A temporary LG model setting touches flash and power loss can interrupt rollback. No keys, passwords, device backups, firmware, binaries, media or private capture logs are supplied.
