# C5 audio supervisor for ARC, eARC and Optical

**Release 0.1.29.** [Start on Boot](../webos/README.md#start-on-boot) is optional. Homebrew Channel runs the verified entry after starting its own SSH service. [The poll loop](src/device/launcher/polling.rs) checks all four physical HDMI images and the shared driver every two seconds while active. [The route planner](src/device/standalone/refresh/inputs.rs) handles repair and readback. The worker stays in recovery until [two fresh checks agree](../webos/README.md#how-the-watchdog-confirms-recovery-in-0126). Both paths share the same worker. Automatic startup requires a confirmed Homebrew invocation and ten seconds of SSH availability. Legacy receipts are retained for removal. Older hardware examples below are historical. Build with `--features lab` only for the separate experiment commands.

[Manual control](MANAGEMENT.md#manual-release-in-0128) bypasses playback checks on Disable and Uninstall. Only the worker holding the installation lease can release the module it loaded.

## Historical implementation and test records
The [Rust launcher and independent boot guard](LAUNCHER.md) passed [two consecutive C5 boots per policy](LAUNCHER.md#recurring-startup-after-a-clean-stop) and [automatic release and reload in Active Standby](LAUNCHER.md#automatic-shutdown-and-wake) on the measured eARC setup. Power-on recovered DTS core and first-stream recovered DTS-HD MA. The tests used temporary startup jobs. An enabled installation across power cycles, deep suspend and a full overnight cycle with automatic renewal remain untested.
The [event-based startup path](LAUNCHER.md#event-based-startup-under-evaluation) is now the default. The [management backend](MANAGEMENT.md) adds explicit installation, the two loading modes, an installation receipt, a one-key restore, removal after a package reinstall and opt-in RAM diagnostics. The [webOS app and native service](../webos/README.md) have been packaged and launched on the reference TV. [Version 0.1.7](MANAGEMENT.md#version-017-hardware-checks) passed both loading policies on a running C5. The C5 passed DTS core and DTS-HD MA over eARC in both playback orders. The app refreshed stale input profiles, released its driver and restored `TrueHD` and all four original HDMI profiles before removal.

One Rust executable handles observations, audio decisions, driver control and recovery on the test C5. One [resident C driver](../resident/README.md) handles ARC, eARC and Optical. The crate forbids unsafe Rust in its own sources. That check covers neither dependencies nor the kernel or driver.

The [standalone modes](STANDALONE.md) include read-only observation, an isolated EDID publication experiment and a bounded eARC playback trial. The playback trial lets LG generate the profiles and makes its decisions on the TV with standard input closed. It runs from RAM. Nothing starts at boot.

The [standalone late-loading worker](DECODER-RETRY.md#standalone-recovery-on-a-running-tv) recovered DTS core and DTS-HD MA streams that LG rejected before driver insertion. It verifies the failed request, checks the HDMI transport and retries the audio route on the TV. The original [peer-assisted test](DECODER-RETRY.md#hardware-trial) remains available for comparison. The worker runs once within a bounded test. Normal supervision does not automatically start it.

The [first-stream listener](FIRST-STREAM.md) waits through ordinary playback with the driver absent. Its guarded RAM trial starts with either DTS core or DTS-HD MA, then checks the other format with the same driver. The listener and the late worker share the decoder recovery path.

The [resident endurance mode](ENDURANCE.md) places the late-loading retry inside the long-running engine. A single driver instance stays loaded from the first recovery through the next format change. Each format needs its own verified output and 20 minutes of steady playback.

The [standby and wake test](STANDBY.md) checks whether that driver survives a normal power transition and LG starts the active HDMI stream again. It records the actual power state, driver owner, new decoder start and fresh eARC output for each format.

The workstation still operates the external sources and simulates remote input selections in the lab. The playback trial temporarily changes a **flash-backed** LG model setting and may cycle eARC to refresh LG's profiles. Independent guards restore the test state after normal expiry or an ordinary failure. Loss of power or a kernel hang can prevent recovery.

## Build and check

Run these commands in this directory on Linux with a recent Rust toolchain.

```sh
cargo fmt --check
cargo clippy --locked --all-targets -- -D warnings
cargo test --locked --all-targets
cargo build --release --locked
```

The TV build uses the `armv7-unknown-linux-musleabihf` target and an ARM cross linker. Compiling the supervisor does not produce the kernel module. The active DTS playback experiments require a matching separately built module, the original measured profiles and an external test source. Private recordings and device credentials are excluded. See [validation](VALIDATION.md) for the tested combinations and limits.

The [offline HDMI packet example](PACKETS.md) tests extraction of an embedded DTS core. It builds separately and is excluded from the supervisor executable. The live policy continues to require source-supplied core on Optical and regular ARC.

## Inputs and receiver roles

The test layout uses an Onn on HDMI 1, a Yamaha or an OREI on HDMI 2 and a Fedora test source on HDMI 3. Device names select test fixtures on the workstation. The Rust cable reader maps a physical socket to its driver index independently of any source name. The ARC publication check follows the input being changed and the return port reported by LG.

The test controller still pins known profiles, firmware, decoder assignments and switch sequences. It only publishes to HDMI 1 and 3. The wiring for a permanent installation must be discovered at runtime. Select the foreground source, derive supported formats from the current receiver and output, and remember each input's original capabilities for that connection. Invalidate those observations on disconnect or a sink change. Leave unrelated inputs alone and use LG's normal behavior when the route is unknown. A future driver must also distinguish HDMI sources from internal apps.

## Stock EDID generation

The [offline EDID generator](GENERATION.md) checks a pending LG profile against the current output and a receiver's reported channels, rates and flags. It can simulate a narrower first offer on eARC and core-only offers on verified ARC or Optical paths. The linked example runs without TV access. The live experiments retain their existing hardware requirements.

The [generator replay](STANDALONE.md) found separate built-in and dynamic audio lists. A one-time modification of either list missed some generations. The [first EDID experiments](FIRST_EDID.md) matched LG's complete target images at two points in generation. The preferred candidate checks the assembled EDID before the writer compares it. A failed emulated write still updated LG's cache, so independent readback remains essential. Live integration and the order of events at boot remain open.

Follow the current receiver and output. In the measured setup, allow DTS core on direct ARC and add DTS-HD only on a capable eARC route. LG has proposed DTS-HD even on direct ARC. Preserve unrelated capabilities and fall back to the original profile on an unknown or unsupported route. Check the EDID read by each source after a reconnect, output change and receiver swap, including when the source wakes late. Confirm restoration without a persistent model change. Audio routing and output verification remain necessary because the EDID only describes what a source may send.

As further tests produce evidence, compare how often each approach interrupts a source or needs a repair. Prefer changing the generator only if the change can stay in RAM, respect every output and restore cleanly. The existing per-input method has a narrower scope and has already passed the [recorded transitions](VALIDATION.md). A shared change could affect several inputs at once.

On Optical, LG replaces the active input's dynamic audio block with a built-in profile and changes the corresponding control record. With the temporary DTS model active, the built-in profile can briefly include DTS-HD. The [Optical filter](src/device/optical_profile.rs) adds only six-channel 48 kHz DTS core to the original non-DTS descriptors on the two measured source inputs. The fixture waits for both devices to read back the filtered profiles before starting Optical playback. Ordinary players could select HD before that update reaches them. Moving the filter into LG's generator remains worth investigating.

The [isolated Optical diagnostic](src/device/optical/dark.rs) measures what happens when the player sends the full DTS-HD MA signal. It leaves LG's wider profile in place temporarily, disables the optical light using the stock mixer and checks both light readbacks. This mode needs a separately verified silent source and the lab controller. It does not enable HD on Optical in normal use. The [paired comparison](VALIDATION.md) found no automatic core extraction. Keep asking the player for core on Optical and direct ARC.

## Timing and standalone operation

The [passive route assessment and offline restoration checks](STANDALONE.md#read-only-diagnosis-after-a-wake-or-a-switch) cover source changes, advisory output limits and stale EDIDs. The offline modes read stdin and write reports. They have no connection to the device control or driver loading paths.

The current test controller has a fixed session budget. A slow start can end a test. Each guard also has its own timeout. The direct ARC experiment observes 620 ms of stable source presence after a change and bounds the wait for that observation. These numbers describe the measured lab setup.

The [standalone observer](src/device/standalone.rs) waits indefinitely for a source or receiver. It discards stale samples and backs off on errors. Keep control requests and provisional audio callbacks individually bounded when connecting this observer to the playback path. Test slow wake, a delayed handshake, a late callback from a prior connection and permanent disconnection before enabling unattended playback.

## How a session works

1. [Device inspection](src/device/mod.rs) checks the firmware, services, receiver, menu, database hashes, four HDMI EDIDs and stock PCM. After a receiver swap a separate stock check can refresh an inactive HDMI 3 profile by selecting the input and returning to HDMI 1. [Driver checks](src/device/driver.rs) compare the selected audio module and eight stock module digests against the tested build.
2. [Guards](src/device/guard.rs) run as separate processes of the same binary. They own the temporary model, driver, test input selection and specific menu changes. They use message deadlines and hard time limits so a lost controller cannot renew a session indefinitely.
3. [Live monitoring](src/device/live.rs) correlates audio counters, source format, decoder slot, underflow and clock checks. [Direct ARC](src/arc.rs) and [Optical](src/device/optical.rs) support DTS core. [eARC](src/earc.rs) supports core and HD. The [switch tests](src/device/resident/outputs.rs) require a fresh matching callback for each new stream and a steady underflow counter. A latched HDMI format alone cannot establish successful recovery.
4. [Resident monitoring](src/device/resident.rs) tracks input, HDMI presence, display and sound changes. It suspends recovery on conflicting user actions. [EDID repair](src/repair.rs) checks the measured profile before allowing a targeted update.
5. [Restoration](src/device/profile.rs) checks ownership before changing each input, verifies the original device records and checks PCM after driver removal. A delayed HDMI 3 record has a narrowly scoped refresh path.

The device modes use fixed operations. The JSON decision interface and `--replay` exercise the same policy code without opening an active hardware session. The original comparison scripts, lab orchestration and measurements are retained on the development workstation. The native C5 path has no Python dependency.
