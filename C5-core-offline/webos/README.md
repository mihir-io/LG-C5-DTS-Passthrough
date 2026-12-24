# DTS Passthrough for webOS

Version 0.1.21 is a development build for **LG OLED77C5PUA, webOS 25, firmware 33.31.69**. All 24 installed files matched the package. Both startup modes passed short standby and wake tests on the reference TV. The latest release remains [0.1.16 with its requirements and removal steps](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.16). This package requires a verified eARC path for automatic startup. It supports DTS core and DTS-HD Master Audio from external HDMI sources. Earlier lab tests passed DTS core over ARC and Optical. This build includes [HDMI badge support](../badges/README.md) for DTS and DTS-HD. See the [controller checks and recovery contract](../supervisor/MANAGEMENT.md).

## Updating to 0.1.21

Stop playback and keep the receiver/soundbar powered. The controller changed in 0.1.21. If the previous version cannot restore the TV, keep the installed audio files and receipt, update the app package and grant access if prompted. Use **Restore options** to finish removing the previous audio software. Then install the new audio software from Overview.

### If restoration gets stuck

The driver can be off while an HDMI input still tells sources it supports DTS. Even a powered-down source can leave that profile behind. Since 0.1.19, **Retry restore** and **Restore TV and uninstall** can repair a recognized profile on an idle Bitstream input while the app is open and the original eARC connection is active. Leave the receiver/soundbar on. HDMI and eARC may reconnect briefly. Keep the app open during this step. Version 0.1.21 rechecks transient mismatches and can repair a profile that LG published again. The app checks every input and keeps the installation receipt if restoration fails. See [the restore tests and limitations](../supervisor/MANAGEMENT.md#version-0119-restoring-unpowered-inputs).

## Moving from 0.1.7

The new webOS ID is `org.c5dts.passthrough` and its local service is `org.c5dts.passthrough.service`. The IPK installs as a separate application. Stop playback, use the previous app to disable DTS and select **Manage → Restore TV and uninstall**. After restoration completes, remove the old control app in Homebrew Channel. Then install the new package and grant the new service access. If the old app was already removed, the new controller can inspect a matching previous receipt and request cleanup without running the earlier executable. Keep the receipt if restoration is pending.

## What changes on the TV

Installing the IPK puts the web app, its native service and two inactive payload files on the TV. Opening it starts a local permission check. The included module does not load on app launch. This build requires a compatible Homebrew Channel installation for administration. The C5 started the replacement service without administrator access after a package update. Review the prompt again if webOS asks for permission. After a successful request the app verifies the TV state. If that read fails it checks once more without repeating the action. If both checks fail, choose **Refresh** to read the current status.

| Screen or action | Result |
| --- | --- |
| Overview → Review access | Explains the administrator permission. Confirming requests it from [Homebrew Channel](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.8.0/services/service.ts#L810-L834) for this package's service. |
| Ready to install | No previous audio installation was found and setup checks passed. This says nothing about active playback. |
| Install | Saves the original HDMI model setting in a receipt, places a disabled supervisor and driver under the Homebrew data directory and adds the guarded startup entry. |
| Startup → At power on | The default. After enablement, load when the HDMI audio path is ready. |
| Startup → First DTS stream | Wait for the first eligible DTS stream. Initial audio may be delayed. The driver then remains available for later tracks in that session. |
| Enable DTS | Saves the selected policy, requests `TrueHD+dts` and permits startup. A request can be pending while the driver waits for a usable route. Keep the app open while it prepares all four HDMI panels in the background. This also runs after changing the active startup mode. |
| Disable DTS | Requests safe release, restores the value saved at installation and verifies the four HDMI profiles. The files and receipt remain for later use. |
| Manage → Refresh HDMI badges | If a badge is missing, reopen the affected input while loaded or listening. May briefly interrupt picture and sound. The return port is excluded. |
| Manage → Restore TV and uninstall | Restores the saved value even if that field changed again. Checks all four HDMI profiles before removing verified audio files and the startup entry. Remove the app package last. |

Use the directional pad and OK, or point and click. Back dismisses a dialog before leaving its page. If release is pending, stop playback and let the app retry. On an error, keep the receipt and review the status. If the app was already deleted, reinstall a matching package and use **Manage** to restore the TV. The app queries the installation record before considering new setup. There is no verified automatic teardown callback from the package manager.

When you select **Disable DTS**, keep the app open. The red caption and icon identify the current phase. The TV may skip a phase or repeat a check. If webOS has kept a stopped decoder assigned to the previous HDMI input, the manager can close that session in the background. **Waiting for playback to stop** means the TV still reports an active decoder. Stop playback on your source. **Restoring HDMI settings** means the driver is off and the TV is checking the original settings on all four inputs. If you choose **Check later**, return to **Manage** to finish the request. See [background HDMI release](../supervisor/MANAGEMENT.md#version-0115-background-hdmi-release) for details.

## How requests reach the controller

The web app sends a fixed operation with an empty object via webOS Luna Service 2. The [C service](service/bridge.c) checks the bus-supplied application ID and [operation list](service/operations.h). It checks the release hashes and runs one controller request at a time. Only the permission probe, unprivileged service restart request and support report are available before administrator authorization. The [Rust controller](../supervisor/src/device/launcher/app.rs) owns installation, state transitions, compatibility, release and removal. The native service exits after about a minute without requests. It is separate from the audio supervisor.

When enabling DTS, the app can [refresh stale source profiles](../supervisor/src/device/standalone/refresh.rs). While DTS is enabled, the [Rust supervisor](../supervisor/src/device/standalone/refresh/watch.rs) continues checking each connected source in both startup modes. It can repair an input if LG replaces its audio capabilities when the HDMI viewer opens or Sound Out changes. Each input keeps its own video capabilities and HDMI physical address. Automatic repairs leave the audio return port alone.

A repair asks the source to read its updated EDID. This can briefly interrupt that input. The supervisor waits during encoded playback or multichannel PCM on the selected input. A stereo PCM carrier can still be active during a repair. Check **Diagnostics → TV sound checklist** for Bitstream, Pass Through and an active eARC connection if DTS-HD is missing. A source that has already chosen another audio format may need playback restarted.

**Disable DTS** and **Restore TV and uninstall** can also repair a stale profile on the active eARC port. The app checks the other inputs first. The return link may drop briefly. If LG falls back to TV Speaker during this repair, the app requests HDMI sound again and checks for an active eARC connection. It leaves the eARC Support toggle unchanged.

If the app cannot confirm eARC, keep the receiver/soundbar connected and powered. Check **Sound Out → HDMI (ARC) Device** on the TV, then select **Retry restore**. Keep the installation and receipt until the app confirms completion.

A source can keep its HDMI clock active after playback stops. The [release check](../supervisor/src/device/driver/late/local/startup.rs) evaluates the decoder slots, source state, output and counters together. A stale DTS-HD request on a stopped decoder can identify the previous HDMI viewer. Closing that viewer in the background still requires an independent check that the audio path is idle before the driver can unload.

## Standby and recovery

Version 0.1.21 listens for power notifications while the driver runs in either startup mode. If the subscription is unavailable, the controller continues polling. A notification can bring a check forward. Only verified quiet hardware, a successful driver release and an independent acknowledgement allow the next automatic start. After an incomplete shutdown the app may still require recovery. A stopped input can stay open while another input is in use. The supervisor now checks both decoders and the hardware mute state. It still requires a minimum of 2.1 seconds of consistent observations before standby release. See [timing, remaining limits and C5 tests](../supervisor/MANAGEMENT.md#version-0121-recovery-and-field-tests).

## Diagnostics and privacy

Open **Diagnostics → TV sound checklist** to review the selected output and input settings. HDMI and Optical both get a check mark. **TV Speaker** shows **No passthrough output selected**. The badge says *selected* until LG confirms an HDMI return link, then shows ARC or eARC and the HDMI port when available. Selecting Optical cannot confirm a physical link or decoder lock.

| TV control | Recommended value | Scope |
| --- | --- | --- |
| Sound Out | HDMI (ARC) Device or Optical | Choose the connection to your receiver/soundbar. |
| Digital Sound Output | Pass Through | Avoid conversion to another digital format. Auto and PCM are alternative preferences. |
| eARC Support | On for eARC | Needed for DTS-HD MA and automatic startup in this build. Optional on Optical. |
| HDMI input audio format | Bitstream | Choose this on each source that sends DTS. Changing the return port’s input format can switch Sound Out to TV Speaker. |

Select a row, review the new value and confirm. Sound can pause or move to a different speaker. The app sends only one fixed LG preference per action. The controller checks the option is active and visible, checks for a changed menu and verifies the resulting setting twice. An unconfirmed change requires a refresh. Opening the checklist and selecting Cancel are read-only. These choices are ordinary TV preferences and remain after removing the app. They are separate from the managed `edidType` restoration.

Verbose logging is off by default. It records event names and elapsed milliseconds in RAM for up to 15 minutes or 16 KiB. Stopping or reaching either limit keeps the history. Starting a new session replaces it. **Diagnostics → Event history → Clear** deletes it. Uninstalling the audio software or a full reboot also removes it. Setup and activation state still require durable writes.

### Optional remote syslog

Remote logging is off by default. This development build has an administrator setting on the installed controller. The on-screen **Verbose logging** switch still controls only the short RAM history. Syslog works independently, including when verbose logging is off. No log is saved to flash.

Use a trusted LAN collector that accepts UDP syslog. The example uses a loopback listener. Substitute the collector’s numeric private IPv4 address and UDP port. These commands require the installed 0.1.21 audio software and administrator access.

```sh
ctl=/var/lib/webosbrew/c5-launcher/bin/c5-supervisor
"$ctl" --c5-app syslog 127.0.0.1:5514
"$ctl" --c5-app syslog status
```

Status confirms local configuration only. To stop forwarding or before changing destinations, run `"$ctl" --c5-app syslog off`. The only additional saved file is the optional private destination setting, `c5-launcher/syslog.conf`. Removing the audio software also removes its setting. Entering an invalid address or disabling forwarding cannot authorize a driver start.

The controller sends lifecycle events, process IDs and boot-relative times to the chosen server. Enabling forwarding also sends [detailed audio and recovery diagnostics](../supervisor/MANAGEMENT.md#detailed-diagnostics). These include input numbers, codec and clock fields, decoder and output status, driver counters, short profile fingerprints and check failures. The sender omits media titles, credentials, complete HDMI profiles and raw device logs. A new setting sends a `forwarding` event so you can verify receipt before enabling audio. The receiving server also sees the source IP. UDP is plaintext and delivery is best effort. Each event gets one nonblocking send. Missing packets are possible, especially during shutdown. The controller never waits for a reply, retries a lost message or saves a backlog. For example, the sequence `standby_released`, `standby_ack`, `standby` indicates successful renewal. A missing event alone cannot establish a crash.

### Support reports

The optional report is generated locally. The preview shows how many retained events it includes, even when logging is off. View details to inspect each entry. If history is unavailable the report says so and omits it. Clear the history and generate a fresh report to exclude existing events. There is no automatic upload. It includes build information, interface availability and derived fingerprints of reference modules and audio libraries. It omits firmware contents, kernels, raw logs, network identifiers, serial numbers and EDID bytes. The report can identify a known build or narrow down differences. It cannot establish compatibility with a new binary on its own.

[Report encoding](ui/report.js) uses JSON schema `c5-qr-v1`. For multiple parts, preserve their order, remove the first line of each part and concatenate the remaining text without separators. Read file records with the included column names. Each recorded file digest uses Base64 of the SHA-256 bytes. A short row means the file was absent or could not be fingerprinted.

When present, `verbose.status` is `recording`, `stopped`, `expired` or `full`. Each entry in `verbose.events` contains the elapsed milliseconds and a zero-based index into `verbose.names`. The rows are ordered and repeated names retain their own timing. A missing or empty history adds no fields. A read failure sets `verboseUnavailable`.

## Build on Linux

Use a clean checkout and a separate build machine. No SDK belongs on the TV. The repository contains the application source and tests. It omits the compiled pair, IPK, private recordings and firmware.

1. Build the [ARMv7 Rust supervisor](../supervisor/README.md) with the default event policy and the [matching C module](../resident/README.md) separately. Put `c5-supervisor`, `earc_route-5.4.ko` the unchanged upstream [NOTICE](../../upstream/kmod/NOTICE) and a copy of [the module license](../../upstream/kmod/LICENSE) named `GPL-2.0.txt` in a private directory. [build-service.sh](build-service.sh) pins this release's exact binary hashes. A different compiler or artifact can change them. A mismatch stops packaging and requires independent review and validation of the pair.
2. Set `PAIR` to that directory and `NDK` to the relocated [webOS Homebrew native toolchain](https://github.com/webosbrew/native-toolchain) root. This build used the ARM webOS Linux gnueabi SDK, a native C compiler, GNU binutils and tar, curl, qemu-arm, and an ARM Linux runtime at `/usr/arm-linux-gnueabi` (override with `ARM_RUNTIME`). QEMU runs the service checks against an ARM Linux runtime with SDK libraries. It does not emulate webOS.
3. Use Node 22 and the [LG webOS CLI](https://webostv.developer.lge.com/develop/tools/cli-installation) with the TV profile. Run the following from this directory with an isolated tooling directory outside the package.

```sh
export TOOLS="$(mktemp -d)"
npm install --prefix "$TOOLS" @webos-tools/cli@3.2.6 playwright@1.56.1 \
    @resvg/resvg-js@2.6.2 qrcode-generator@1.4.4 @fontsource-variable/inter@5.2.8 jsqr@1.4.0
export NODE_PATH="$TOOLS/node_modules"
export PATH="$NODE_PATH/.bin:$PATH"
playwright install chromium
sh package.sh
node tests/ui.cjs
node tests/preview.cjs
```

The package build checks the input pair, exercises service dispatch, builds the ARM service, renders icons and includes a checksum-verified [DTS wordmark](https://github.com/simple-icons/simple-icons/blob/16.0.0/icons/dts.svg). See [notices](notices.txt). The CLI identifies the HTML entry point as architecture-independent. The packaging script sets the final architecture to ARM for the native service, then reopens the package to check its contents and permissions. Output goes to `build/dist`. Preview images in `build/screens` use simulated data and are excluded from the IPK.

## Validation boundary

- The browser test opened the UI extracted from the package with a simulated service. It passed 285 checks, including remote navigation, permission handling, setup, restoration, recovery after reinstall, display bounds, logo baseline alignment, QR decoding for active, stopped, expired, full and cleared histories, all seven sound settings, ARC and Optical selection, return-port speaker fallback, stale values and rejected readbacks.
- On an OLED77C5PUA running 33.31.69, webOS registered the 0.1.0 ARM package and launched the app. The local service began unprivileged. After explicit approval, it ran with administrator access and the app showed **Compatibility verified** and **Ready to install**. A separate read-only check matched eight reference modules and six audio libraries. The 0.1.1 update exchanged only interface resources and package metadata. It launched successfully but the service started unprivileged again.
- The C5 registered 0.1.2 and all 24 installed files matched the IPK. Through the app, we changed all four HDMI inputs from Bitstream to PCM and back, tested Auto and PCM from Pass Through, switched eARC off and on, and selected Optical, TV Speaker and HDMI. The app and independent LG queries agreed on the requested changes. Cancel left the original input format intact.
- Changing HDMI 2 to PCM on this C5 also switched the TV to its speakers. Bitstream alone left it there. Reselecting HDMI (ARC) Device restored eARC. The test restored all seven preferences, the prior output memory, AV sync, sound mode, volume and HDMI 3. The app now warns about the detected return port before a change.
- LG registered 0.1.3 and all 24 files matched the verified package. The updated app launched without administrator permissions. On the TV, the packaged controller included the same recording event in the active and stopped support reports. Clear removed the RAM file and the next report omitted the event history.
- The startup directory stayed empty, the driver stayed unloaded and the model remained `TrueHD`. The configuration databases, EDID cache and Homebrew startup script matched the pre-install baseline.
- On this C5, **Install → Done** created a disabled installation. Manage showed a verified receipt with `TrueHD` saved and no active policy. Reopening the app preserved that state. Canceling installation created no files and canceling removal preserved the installation.
- **Manage → Restore TV and uninstall** returned to **Ready to install** and removed the managed files and startup entry. All 24 control package files remained intact. The service retained its Homebrew access. The effective and saved model values were already `TrueHD`, so this check required no configuration write.
- A separate **At power on** trial on the running TV passed DTS core and DTS-HD MA over eARC after an HDMI profile refresh, re-enabling and a PCM input. The same driver handled both silent clips. The app restored the original `TrueHD` setting and uninstalled the audio software.
- **Version 0.1.3 limitation.** A saved setting can change before LG refreshes the active HDMI profiles. During cleanup the source still saw DTS after removal. When Sound Out changed to TV Speaker during the eARC refresh, the app rejected a stale request and an independent test guard restored HDMI and eARC. All four HDMI profiles then matched the originals. See [observations and limits](../supervisor/MANAGEMENT.md#activation-through-the-app-on-the-c5).
- **Version 0.1.7, firmware 33.31.69.** The C5 passed DTS core and DTS-HD MA over eARC in both playback orders. The app refreshed stale input profiles, released its driver and restored `TrueHD` and all four original HDMI profiles before removal. See the [test details](../supervisor/MANAGEMENT.md#version-017-hardware-checks).
- **Version 0.1.8, offline.** The release build checked the application and service IDs, package metadata and all 24 payload files. The packaged interface covered badge refresh, cancel, failure and audio return port exclusion. Both Rust builds reproduced the previous release’s 2,249 recorded decisions and 34 fault rejections. See [badge tests and limits](../badges/README.md#tests-and-limits).
- **Version 0.1.9.** Verified the package installation on the C5 and tested the stopped PCM and stale EDID fixes offline. The live run then exposed a second stopped audio state that required leaving the app to finish removal. See [validation](../supervisor/MANAGEMENT.md#version-019-validation).
- **Version 0.1.10.** See [C5 test results and limits](../supervisor/MANAGEMENT.md#version-0110-manager-release). The panel now confirms that it read the supplied data during a refresh.
- **Version 0.1.11.** Both startup modes prepared all four HDMI panels in the background with the manager in front. See [measurements and limits](../supervisor/MANAGEMENT.md#version-0111-background-hdmi-panels).
- **Version 0.1.12, offline.** The packaged UI passed 368 assertions. During a simulated busy status read after an access grant the app recovered with a second read. Two failed reads produced a status warning. A rejected operation still showed a failure. Both startup modes ran badge preparation once after a transient verification failure. The native service, Rust supervisor and kernel module match 0.1.11 byte for byte.
- **Version 0.1.15.** Four live DTS-HD MA sessions ended through the manager in both startup modes, including cases where the source kept playing. An additional First DTS stream startup needed recovery before the successful retry. See [timing, checks and limitations](../supervisor/MANAGEMENT.md#version-0115-background-hdmi-release).
- **Version 0.1.16.** The IPK was installed on the reference C5. The packaged UI passed 420 offline assertions. Repeated service checks keep the dialog, phase caption and remote focus in place. The audio service, supervisor and kernel module match 0.1.15 byte for byte.
- **Version 0.1.17, offline.** The packaged UI passed 429 assertions. The Rust suites passed on the builder and under ARM emulation. A separate replay exercised recovery with lost service replies and another stale input during reconnection.
- **Version 0.1.17 on the C5.** The app restored all four physical profiles, recovered HDMI Sound Out from TV Speaker and waited for the active eARC transmitter. The supervisor rearmed on two shutdowns with Quick Start+ off. Disable can still wait if two HDMI decoders remain bound. An input can also lose its DTS profile when the HDMI viewer opens after a repair. See [test results and remaining issues](../supervisor/MANAGEMENT.md#app-restore-and-power-cycles-on-the-c5).
- **Version 0.1.18.** The C5 and the connected computer agreed on the HDMI 3 profile and both DTS formats. Using the app to switch to Optical and back triggered four verified input updates. The same driver handled both silent eARC playback tests. See [source profile checks and limits](../supervisor/MANAGEMENT.md#version-0118-source-profiles).
