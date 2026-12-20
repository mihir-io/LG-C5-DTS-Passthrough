# LG C5 DTS passthrough

**[Download v0.1.16 and read the requirements](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.16)**

The [webOS app](C5-core-offline/webos/README.md) targets a rooted **LG OLED77C5PUA running webOS 25, firmware 33.31.69**. Automatic startup requires Homebrew Channel, the verified kernel and configuration, and a matching eARC receiver/soundbar. The app checks the TV before installation.

## App screenshots

The Overview shows whether the driver is loaded and which startup mode is selected. These screenshots use the v0.1.16 app with simulated TV status. Select any image to enlarge it.

[![DTS Passthrough Overview with the driver loaded, DTS enabled and At power on selected](docs/screenshots/overview.png)](docs/screenshots/overview.png)

| Startup mode | TV sound checklist |
| :---: | :---: |
| [![Startup mode with the First DTS stream option selected](docs/screenshots/startup.png)](docs/screenshots/startup.png) | [![Diagnostics checklist showing eARC on HDMI 2, Pass Through and each HDMI input set to Bitstream](docs/screenshots/sound-checklist.png)](docs/screenshots/sound-checklist.png) |
| **Manage** | **Disabling DTS** |
| [![Manage screen with the installation receipt, Disable DTS, Refresh HDMI badges and uninstall controls](docs/screenshots/manage.png)](docs/screenshots/manage.png) | [![Disable dialog with Restoring HDMI settings highlighted in red while the TV checks all four inputs](docs/screenshots/disable.png)](docs/screenshots/disable.png) |

## Setup and compatibility

**What’s new in 0.1.16** — a red caption and icon identify each phase of disabling DTS. The dialog keeps remote focus between checks. Enabling DTS prepares the HDMI badges in the background. The manager can close a stopped HDMI session without switching inputs and verifies all four HDMI profiles during restoration.

**Compatibility** — the kernel module is experimental and specific to the verified firmware build. Use an external HDMI player with a compatible eARC receiver or soundbar. Earlier lab tests covered DTS core over regular ARC and Optical. This package requires eARC for startup.

**Upgrading** — 0.1.15 can be updated in place. If prompted, grant access again in the app. For earlier versions, disable DTS and complete **Manage → Restore TV and uninstall** before replacing the audio software. See [setup and removal](C5-core-offline/webos/README.md).

**Known limitation** — one First DTS stream startup needed **Restore setting** before a successful retry. See the [on-device tests with the same supervisor and driver](C5-core-offline/supervisor/MANAGEMENT.md#version-0115-background-hdmi-release).

## Documentation and source

* [Rust supervisor](C5-core-offline/supervisor/README.md) and [validation notes](C5-core-offline/supervisor/VALIDATION.md)
* [Upstream C audio module and attribution](upstream/README.md)
* [Resident C5 audio policy for Optical and HDMI return](C5-core-offline/resident/README.md)
* [C module review](C5-core-offline/resident/hybrid/AUDIT.md) and [offline C/Rust comparison](C5-core-offline/resident/hybrid/README.md)
* [HDMI information badges and cached panel refresh](C5-core-offline/badges/README.md)
* [Earlier isolated Optical experiment](C5-core-offline/optical/README.md)
* [C test components](C5-core-offline) include earlier audio interface and watchdog experiments. The active C5 setup uses one Rust binary with independent guard processes and the separately built C audio module.

Run `cargo test --locked` from the supervisor directory on Linux. The tests bundled with the crate use no live devices. The original Python implementation, laptop test scripts and raw lab captures remain local for comparison. No Python runtime is required on the TV.

The audio software changes a saved HDMI setting and loads a kernel module. Review the risks and recovery instructions before enabling it. Stop playback and use **Manage → Restore TV and uninstall** before deleting the control app. Removing the IPK alone can leave the startup job and setting behind. Git contains the project sources. The release provides the ARM IPK, checksums and matching module source archive. No LG firmware or recordings are included.
