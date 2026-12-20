# LG C5 DTS passthrough

**[Download the v0.1.8 prerelease and read the requirements](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.8)**

The [webOS app](C5-core-offline/webos/README.md) targets a rooted **LG OLED77C5PUA running webOS 25, firmware 33.31.69**. Automatic startup requires Homebrew Channel, the verified kernel and configuration, and a matching eARC receiver/soundbar. The app checks the TV before installation.

**0.1.16 is in testing.** The disable dialog shows each phase in red and keeps the remote focus in place between checks. This UI update has been tested offline.

**0.1.15 on the C5.** The [manager](C5-core-offline/webos/README.md) can close a stopped background HDMI viewer during disable and verify that the driver is safe to unload. [Four on-device disable tests](C5-core-offline/supervisor/MANAGEMENT.md#version-0115-background-hdmi-release) completed without switching back to HDMI. A separate First DTS stream startup needed recovery. The download above remains the 0.1.8 prerelease.

**0.1.8 introduces a new webOS app ID and experimental DTS and DTS-HD badges.** It passed offline checks and still needs live validation. To upgrade from 0.1.7, disable DTS, use **Manage → Restore TV and uninstall** in the previous version, then remove the old app before installing the new IPK. See [migration and setup](C5-core-offline/webos/README.md#moving-from-017).

The earlier 0.1.7 release on the C5 passed DTS core and DTS-HD MA over eARC in both playback orders. The app refreshed stale input profiles, released its driver and restored `TrueHD` and all four original HDMI profiles before removal. See [hardware results and limitations](C5-core-offline/supervisor/MANAGEMENT.md#version-017-hardware-checks). Earlier lab tests covered DTS core over regular ARC and Optical. This package requires eARC for startup.

* [Rust supervisor](C5-core-offline/supervisor/README.md) and [validation notes](C5-core-offline/supervisor/VALIDATION.md)
* [Upstream C audio module and attribution](upstream/README.md)
* [Resident C5 audio policy for Optical and HDMI return](C5-core-offline/resident/README.md)
* [C module review](C5-core-offline/resident/hybrid/AUDIT.md) and [offline C/Rust comparison](C5-core-offline/resident/hybrid/README.md)
* [HDMI information badges and cached panel refresh](C5-core-offline/badges/README.md)
* [Earlier isolated Optical experiment](C5-core-offline/optical/README.md)
* [C test components](C5-core-offline) include earlier audio interface and watchdog experiments. The active C5 setup uses one Rust binary with independent guard processes and the separately built C audio module.

Run `cargo test --locked` from the supervisor directory on Linux. The tests bundled with the crate use no live devices. The original Python implementation, laptop test scripts and raw lab captures remain local for comparison. No Python runtime is required on the TV.

The audio software changes a saved HDMI setting and loads a kernel module. Review the risks and recovery instructions before enabling it. Stop playback and use **Manage → Restore TV and uninstall** before deleting the control app. Removing the IPK alone can leave the startup job and setting behind. Git contains the project sources. The release provides the ARM IPK, checksums and matching module source archive. No LG firmware or recordings are included.
