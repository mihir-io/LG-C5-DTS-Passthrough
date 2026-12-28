# DTS Passthrough for webOS

Version 0.1.29 targets **LG OLED77C5PUA, webOS 25, firmware 33.31.69**. The compatible C module is unchanged. Use the measured eARC setup for initial driver loading. DTS-HD Master Audio requires eARC. ARC and Optical profiles offer DTS core only.

Manual activation is the default. **Manage → Start on Boot** is optional. Installing the audio software alone creates no startup job. The switch controls future boots independently of current playback. **Disable DTS** and **Restore TV and uninstall** also cancel automatic startup.

## Start on Boot

When you opt in, the controller places a verified copy of itself at `/var/lib/webosbrew/init.d/41-c5-dts`. The installation receipt records its path and expected hash. Turning the switch off removes only that verified entry. Homebrew Channel's startup script, its preferences and SSH settings are read-only to this feature. It neither creates a systemd service nor stores login credentials.

The tested Homebrew startup script, its SSH preference, a running Homebrew Dropbear owning the IPv4 port 22 listener, and a connected LAN are required. These checks cannot guarantee a remote login from a particular computer. At startup the job allows up to eight seconds for the network to appear, then waits ten continuous seconds with repeated SSH, network and cancellation checks before starting DTS. Removing the startup entry before the end of the countdown cancels the pending automatic start. Turning the switch off during normal operation leaves the current driver running.

Homebrew runs the job synchronously and keeps its own failsafe marker until ten seconds after all jobs return. Driver checks begin after the SSH countdown. They can retry for up to 25 seconds while the audio services initialize. A separate 55-second bound protects Homebrew's startup queue. A successful load hands off to the normal two-second watchdog. HDMI profile reconciliation and badge updates can continue after the job returns.

Loading does not require silence, an active PCM source or a particular incoming codec. The controller checks firmware compatibility, ownership, audio services, DSP health, driver layout and the original gate before insertion. An already running decoder can continue playing. Only a separately verified, rejected DTS stream qualifies for an audio restart.

## Manual controls

Version 0.1.29 wakes the supervisor on a manual stop and overlaps read-only checks while eARC recovers. Keep the app open until all four HDMI inputs have been verified. One DTS-HD MA test on the qualified C5 took 16.48 seconds from the first logged disable request to profile verification. Other setups may take longer.

Choose **Enable DTS** or **Disable DTS** even while a source is playing. The change may interrupt picture and sound. Disable and uninstall request removal directly from the worker that loaded the driver. They do not need a stopped decoder, a specific audio format, a silent PCM source or a switch back to the HDMI viewer. A busy kernel reference, another driver owner or a power transition can still block removal. Background maintenance retains its quiet checks.

If initialization fails, the worker requests safe release, restores the saved setting and tries to withdraw stale offers on ordinary source ports. It never resets the active return link in the background. If any profile remains unverified, use **Retry restore** in the app. If the HDMI viewer opened before the supervisor and shows no badge, use **Manage → Refresh HDMI badges** for that input. This refresh can interrupt the picture.

A restart during the Homebrew protection window can skip all normal startup jobs on the following boot, including normal SSH startup. This does not repair earlier webOS configuration changes, detect later faults or permanently cancel subsequent starts. No separate DTS boot marker or shutdown rearm logic is installed. A change to the reviewed Homebrew startup script requires requalification.

## Updating to 0.1.29

Stop playback and keep the receiver/soundbar powered. Save your Syslog destination. In the existing app, choose **Manage → Restore TV and uninstall** and wait for confirmation. Update the app package, grant access if prompted, then install the audio software from Overview. Restore Syslog under Diagnostics if needed. Automatic startup is off by default.

The driver requires the verified controller and module to share the qualified installation directory. A test of a separate controller directory failed this check and automatically restored the original model value. The package keeps the original path check.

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
| Install | Saves the original HDMI setting and places the inactive driver and supervisor under the Homebrew data directory. |
| Enable DTS | Saves `TrueHD+dts` and starts one supervisor. The app shows **Turning DTS on** until the driver reports ready. Leave the app open while it prepares the HDMI panels. |
| Manage → Start on Boot | Registers or withdraws the optional Homebrew startup entry. Current playback continues. |
| Disable DTS | Cancels automatic startup, requests safe release, restores the value saved at installation and verifies the four HDMI profiles. The files and receipt remain for later use. |
| Manage → Refresh HDMI badges | If a badge is missing, reopen the affected input while enabled. May briefly interrupt picture and sound. The return port is excluded. |
| Manage → Restore TV and uninstall | Restores the saved value even if that field changed again. Checks all four HDMI profiles before removing verified audio files and any verified legacy startup entry. Remove the app package last. |

Use the directional pad and OK, or point and click. Back dismisses a dialog before leaving its page. If release is pending, keep the app open while it retries. On an error, keep the receipt and review the status. If the app was already deleted, reinstall a matching package and use **Manage** to restore the TV. The app queries the installation record before considering new setup. There is no verified automatic teardown callback from the package manager.

When you select **Disable DTS**, keep the app open. **Unloading the driver** means the supervisor is releasing its module. **Driver still in use** means the kernel reports a reference. **Restoring HDMI settings** means the app is checking the original settings on all four inputs. If you choose **Check later**, return to **Manage** to finish the request. Upgrading the UI alone leaves the old worker in charge until its audio software has been removed and replaced.

## How requests reach the controller

The web app sends fixed operations via webOS Luna Service 2. Only the destination-specific Syslog methods accept a payload, one numeric IPv4 address and UDP port. All other methods require an empty object. The [C service](service/bridge.c) checks the bus-supplied application ID and [operation list](service/operations.h). It checks the release hashes and runs one controller request at a time. Only the permission probe, unprivileged service restart request and support report are available before administrator authorization. The [Rust controller](../supervisor/src/device/launcher/app.rs) owns installation, state transitions, compatibility, release and removal. The native service exits after about a minute without requests. It is separate from the audio supervisor.

[One Rust worker](../supervisor/src/device/launcher/polling.rs) scans the TV immediately, then targets a two-second interval while the TV is active. A slow operation can extend a pass. The next pass never overlaps it. The worker checks the driver once for the entire TV. It reads each physical HDMI profile, including unused sockets and the return port. It checks the current audio settings and receiver capabilities before deciding which source profiles need repair.

**Enable DTS and Disable DTS** request an immediate [foreground refresh](../supervisor/src/device/standalone/refresh/switch.rs) on all four inputs with the verified eARC setup. The app checks every profile first, refreshes the return port last and verifies all four profiles again after eARC reconnects. This can interrupt picture and sound. A matching profile still gets a refresh request. The app waits for a safe driver release before restoring the original profiles. An unverified return route retains the more limited restoration checks.

[HDMI profile repair](../supervisor/src/device/standalone/refresh/inputs.rs) changes only supported audio descriptors on the affected input. An active ARC/eARC return cable is excluded from automatic publishing. PCM input preferences remain in effect. A detected regression triggers a repair attempt in the same pass. A firmware mismatch, active audio or an unowned module can prevent immediate driver replacement.

### How the watchdog confirms recovery in 0.1.26

A repair stays open until two consecutive observations agree. A two-second pause spaces out retries. Elapsed time alone can never finish a repair. Disable can interrupt recovery and still follows the safe release checks.

* After inserting or replacing the driver, discard the earlier HDMI reads. If a DTS stream was already rejected, complete the decoder recovery and output checks before marking that driver instance verified.
* Read all four HDMI images again. Check each source against its own input setting and the current receiver capabilities. For the active return port, validate its EDID and the return link. Its source offer can differ while it carries ARC or eARC.
* Confirm the same driver, hooks, DSP status, model setting, output route, receiver capabilities, cable levels and profiles. On a clocked DTS stream with an HDMI input in front, also require an open, connected, unmuted passthrough output. This verifies the TV side only.
* If a read fails, the route changes or a repair is still needed, discard the partial confirmation. Continue checking without another hot-plug reset on a port already pulsed during this recovery. A repeat EDID write can request publication with the reset flag off. Once verification succeeds, the next independent fault can request a new pulse.

The supervisor keeps this history in RAM. The unchanged two-second scan still reads the driver and all four EDIDs. It can reuse the confirmed profile decision when the driver identity, profile bytes, settings and reported receiver state match. Syslog can report `recovery_pending` and `recovery_verified` transitions.

**Disable DTS** and **Restore TV and uninstall** can also repair a stale profile on the active eARC port. The app checks the other inputs first. The return link may drop briefly. If LG falls back to TV Speaker during this repair, the app requests HDMI sound again and checks for an active eARC connection. It leaves the eARC Support toggle unchanged.
If the app cannot confirm eARC, keep the receiver/soundbar connected and powered. Check **Sound Out → HDMI (ARC) Device** on the TV, then select **Retry restore**. Keep the installation and receipt until the app confirms completion.

A source can keep its HDMI clock active after playback stops. The [automatic release check](../supervisor/src/device/driver/late/local/startup.rs) evaluates the decoder slots, source state, output and counters together during unattended maintenance. Manual Disable and Uninstall skip that check.

## Power and recovery

While suspended, the worker skips hardware checks. If RAM survives standby it can continue on wake. A full boot runs the optional Homebrew job only if Start on Boot is enabled. There is no first-stream listener. The saved HDMI model key can survive a restart. The app offers manual activation or **Manage → Restore HDMI setting** in that case. Selecting **Disable DTS** and waiting for confirmation before shutdown is the way to leave the TV in stock audio mode.

## Diagnostics and privacy

Open **Diagnostics → TV sound checklist** to review the selected output and input settings. HDMI and Optical both get a check mark. **TV Speaker** shows **No passthrough output selected**. The badge says *selected* until LG confirms an HDMI return link, then shows ARC or eARC and the HDMI port when available. Selecting Optical cannot confirm a physical link or decoder lock.

| TV control | Recommended value | Scope |
| --- | --- | --- |
| Sound Out | HDMI (ARC) Device or Optical | Choose the connection to your receiver/soundbar. |
| Digital Sound Output | Pass Through | Avoid conversion to another digital format. Auto and PCM are alternative preferences. |
| eARC Support | On for eARC | Needed for DTS-HD MA and initial driver loading in this build. Optional on Optical. |
| HDMI input audio format | Bitstream | Choose this on each source that sends DTS. Changing the return port’s input format can switch Sound Out to TV Speaker. |

Select a row, review the new value and confirm. Sound can pause or move to a different speaker. The app sends only one fixed LG preference per action. The controller checks the option is active and visible, checks for a changed menu and verifies the resulting setting twice. An unconfirmed change requires a refresh. Opening the checklist and selecting Cancel are read-only. These choices are ordinary TV preferences and remain after removing the app. They are separate from the managed `edidType` restoration.

Verbose logging is off by default. It records event names and elapsed milliseconds in RAM for up to 15 minutes or 16 KiB. Stopping or reaching either limit keeps the history. Starting a new session replaces it. **Diagnostics → Event history → Clear** deletes it. Uninstalling the audio software or a full reboot also removes it. Setup and activation state still require durable writes.

### Syslog

Open **Diagnostics → Syslog** after installing the audio software and granting TV access. Forwarding starts off. It works with any compatible RFC 5424 UDP Syslog receiver on a trusted private IPv4 network. It works independently of the short in-memory **Verbose logging** switch. Turning forwarding on or off has no effect on DTS playback or driver startup.

1. Select **Destination**, enter the local server's IPv4 address and UDP port, and select **Save**. Use the remote's number keys or the built-in keypad. The initial port suggestion is 5514. Use the port your receiver listens on.
2. Select **Forwarding → Start forwarding**. The server will see the TV's source IP. UDP sends plaintext, so use a trusted network.
3. Select **Send test message** and look for `syslog_test` from `c5-dts` on the server. A successful local send cannot confirm delivery.
4. Select **Forwarding** again to stop without losing the destination. To change servers during logging, edit the destination and confirm **Switch server**.

Only the setting is stored on flash. The private file `c5-launcher/syslog.conf` is replaced atomically through `syslog.pending`. Uninstallation removes both. The support report excludes the destination and transmitted messages. The installed controller still accepts `--c5-app syslog status`, `--c5-app syslog pause` to stop, or `--c5-app syslog off` to stop and forget the destination.

The controller sends lifecycle events, process IDs and boot-relative times to the chosen server. Enabling forwarding also sends [detailed audio and recovery diagnostics](../supervisor/MANAGEMENT.md#detailed-diagnostics). These include input numbers, codec and clock fields, decoder and output status, driver counters, short profile fingerprints and check failures. The sender omits media titles, credentials, complete HDMI profiles and raw device logs. Starting forwarding sends a `forwarding` event so you can verify receipt before enabling audio. The receiving server also sees the source IP. UDP is plaintext and delivery is best effort. Each event gets one nonblocking send. Missing packets are possible, especially during shutdown. The controller never waits for a reply, retries a lost message or saves a backlog.

### Support reports

The optional report is generated locally. The preview shows how many retained events it includes, even when logging is off. View details to inspect each entry. If history is unavailable the report says so and omits it. Clear the history and generate a fresh report to exclude existing events. There is no automatic upload. It includes build information, interface availability and derived fingerprints of reference modules and audio libraries. It omits firmware contents, kernels, raw logs, network identifiers, serial numbers and EDID bytes. The report can identify a known build or narrow down differences. It cannot establish compatibility with a new binary on its own.

[Report encoding](ui/report.js) uses JSON schema `c5-qr-v1`. For multiple parts, preserve their order, remove the first line of each part and concatenate the remaining text without separators. Read file records with the included column names. Each recorded file digest uses Base64 of the SHA-256 bytes. A short row means the file was absent or could not be fingerprinted.

When present, `verbose.status` is `recording`, `stopped`, `expired` or `full`. Each entry in `verbose.events` contains the elapsed milliseconds and a zero-based index into `verbose.names`. The rows are ordered and repeated names retain their own timing. A missing or empty history adds no fields. A read failure sets `verboseUnavailable`.

## Build on Linux

Use a clean checkout and a separate build machine. No SDK belongs on the TV. The repository contains the application source and tests. It omits the compiled pair, IPK, private recordings and firmware.

1. Build the [ARMv7 Rust supervisor](../supervisor/README.md) with default features and the [matching C module](../resident/README.md) separately. Put `c5-supervisor`, `earc_route-5.4.ko` the unchanged upstream [NOTICE](../../upstream/kmod/NOTICE) and a copy of [the module license](../../upstream/kmod/LICENSE) named `GPL-2.0.txt` in a private directory. [build-service.sh](build-service.sh) pins this release's exact binary hashes. A different compiler or artifact can change them. A mismatch stops packaging and requires independent review and validation of the pair.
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

## Earlier hardware validation

The following observations apply to the revisions named. Version 0.1.25 was tested on the C5 using the app and a connected eARC receiver. The active source independently confirmed the new audio formats on HDMI 3. The TV supplied the readback for all four ports. The two-second polling interval is unchanged. A source that holds a stale decoder state can still delay safe driver loading or removal.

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
