# LG C5 DTS passthrough

Experimental, firmware-specific work on HDMI audio for an LG C5. The objective is DTS core on direct ARC and DTS core or DTS-HD MA on eARC. This is a development repository. No automatic installation or boot service is included.

* [Rust supervisor](C5-core-offline/supervisor/README.md) and [validation notes](C5-core-offline/supervisor/VALIDATION.md)
* [Upstream C audio module and attribution](upstream/README.md)
* [Lab code](C5-core-offline) includes the C hardware-interface prototypes and guards, Python capture and replay tools, and earlier experimental controllers. The C prototypes are not all part of the active signal path.

For Rust tests run `cargo test --locked` from the supervisor directory on Linux. Python lab tools require separately collected reference data and device-specific setup. Example network endpoints use the reserved documentation subnet 192.0.2.0/24. Set `C5_BUILDER` for the build host. The original scripts and recording hashes are kept locally for comparisons. Historical payload checks can intentionally fail on parameterized or changed inputs.

Do not run live experiments on another TV or software build. They can interrupt audio and video. A temporary LG model setting touches flash and power loss can interrupt rollback. No keys, passwords, device backups, firmware, binaries, media or private capture logs are supplied.
