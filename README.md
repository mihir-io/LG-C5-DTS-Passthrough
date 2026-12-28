# LG C5 DTS passthrough

Pass DTS core and DTS-HD Master Audio from an HDMI player through a rooted **LG OLED77C5PUA running webOS 25, firmware 33.31.69**, to an eARC receiver or soundbar.

**[Download v0.1.29 and check compatibility](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.29)** · [Setup, recovery and removal](C5-core-offline/webos/README.md) · [How it works](C5-core-offline/supervisor/MANAGEMENT.md)

> [!WARNING]
> This experimental package saves an HDMI setting and loads a kernel module built for one verified TV configuration. An interrupted write or failed driver load can disrupt audio or startup. Check the kernel, stock drivers and receiver requirements in the release notes and have a recovery method available before enabling DTS.

## Setup and compatibility

1. **Upgrading an earlier version?** Stop playback, leave the receiver or soundbar on and save your Syslog destination if you use one. In the old app, choose **Manage → Restore TV and uninstall**. Wait for confirmation that all four inputs have been restored before replacing the package.
2. Connect a compatible eARC receiver or soundbar to HDMI 2 and the player to another input. Select **HDMI (ARC) Device**, enable **eARC Support**, choose **Pass Through** for Digital Sound Output and **Bitstream** for the source input. Set the player to bitstream DTS.
3. Install the ARM IPK using Homebrew Channel. Open the app, grant administrator access when prompted and review **Diagnostics → Sound checklist**. From Overview, install the audio software and choose **Enable DTS**. Picture and sound can briefly drop while HDMI reconnects.
4. **Manual activation is the default.** To opt in to **Manage → Start on Boot**, Homebrew Channel must already start its SSH server and the app must verify it is running. The app leaves SSH settings alone. **Disable DTS** also cancels automatic startup.

Initial activation requires the verified eARC setup. Earlier tests demonstrated DTS core on ARC and Optical. DTS-HD MA requires eARC. This project covers external HDMI sources. It does not add DTS decoding to internal streaming apps or the TV speakers.

## What changed since v0.1.16

- One Rust supervisor checks the shared driver and all four input profiles every two seconds. It verifies recovery before resuming normal checks. Background repair protects an active audio return link.
- Manual enable and disable can run during playback. Version 0.1.29 responds faster to stop requests and checks the four profiles while eARC reconnects. [Read the timing results](C5-core-offline/supervisor/MANAGEMENT.md#faster-manual-stop-in-0129).
- **Diagnostics → Syslog** can forward detailed events to a local UDP server. Use a trusted network. Forwarding is optional, unencrypted and independent of playback.

## App screenshots

These images show the packaged v0.1.29 interface with simulated TV status. Select an image to enlarge it.

[![Overview with DTS enabled and the driver loaded](docs/screenshots/overview.png)](docs/screenshots/overview.png)

| Manage | Diagnostics |
| --- | --- |
| [![Manage automatic startup, HDMI badges and removal](docs/screenshots/manage.png)](docs/screenshots/manage.png) | [![Diagnostics with verbose logging, Syslog and event history](docs/screenshots/diagnostics.png)](docs/screenshots/diagnostics.png) |
| **Sound checklist** | **Disabling DTS** |
| [![Check HDMI and audio settings](docs/screenshots/sound-checklist.png)](docs/screenshots/sound-checklist.png) | [![Disable progress while webOS closes the previous HDMI session](docs/screenshots/disable.png)](docs/screenshots/disable.png) |

## Removing the audio software

Choose **Manage → Restore TV and uninstall** before deleting the app in Homebrew Channel. Keep the receiver or soundbar on and wait for all four inputs to be verified. If the app was removed first, reinstall the matching package and finish restoration. Removing the IPK alone can leave the saved setting and startup entry behind.

## Documentation and source

* [Rust supervisor](C5-core-offline/supervisor/README.md) and [validation notes](C5-core-offline/supervisor/VALIDATION.md)
* [Upstream C audio module and attribution](upstream/README.md)
* [Resident C5 audio policy for Optical and HDMI return](C5-core-offline/resident/README.md)
* [C module review](C5-core-offline/resident/hybrid/AUDIT.md) and [offline C/Rust comparison](C5-core-offline/resident/hybrid/README.md)
* [HDMI information badges and cached panel refresh](C5-core-offline/badges/README.md)
* [Earlier isolated Optical experiment](C5-core-offline/optical/README.md)
* [C test components](C5-core-offline) include earlier audio interface and watchdog experiments. The current package uses the Rust supervisor and the separately built C audio module.

Run `cargo test --locked` from the supervisor directory on Linux. The tests bundled with the crate use no live devices. The original Python implementation, laptop test scripts and raw lab captures remain local for comparison. No Python runtime is required on the TV.
