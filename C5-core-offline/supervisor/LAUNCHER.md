# Rust launcher and independent boot guard

**Development implementation for the C5 on 33.31.69.** The launcher ran in bounded RAM trials with real HDMI traffic on a fully started C5. A separate one-use timing job ran during [three stock restarts](#real-homebrew-job-timing) and [two restarts with DTS enabled in the model](#startup-with-truehddts). Driver activation during boot, clean shutdown and wake behavior still need testing. No installer or automatic driver startup job is included.

## What starts

One executable serves two processes. The controller observes the active source and performs a single verified audio retry if LG already rejected it. A separate owner runs from a verified RAM copy, holds the installation lock and is the only process in the launcher that can insert or retire the driver. The controller can send a candidate digest, confirmation and heartbeats. It cannot supply an insertion command, address, mixer value or new timeout.

| Preference | Before the first stream | If a valid DTS stream is already present |
| --- | --- | --- |
| Disabled or unarmed | Skip activation. Reconcile a previous owned change only with a valid receipt and the module absent. | Leave playback to LG. |
| `power-on` | Wait for working LG services, a qualified eARC receiver and a stable, stopped graph or supported stereo PCM. Defer during other audio. | Reconstruct the rejected start and verify it again before loading. |
| `first-stream` | Poll the HDMI hint without inserting a module for silence, PCM or Dolby. No test duration or workstation heartbeat applies. | Use the same evidence path, including its freshness requirements. |

There is one attempt per permission. Both preferences leave the same driver resident across subsequent tracks. A connected device that chose PCM from a previous HDMI offer may keep sending PCM. Changing the TV decoder cannot change that choice.

The first unattended activation path targets the **measured eARC configuration**. It identifies the actual HDMI source and excludes the return port. The C5-specific firmware, configuration preimages, service records, receiver checks and audio graph limits still apply. The earlier successful ARC and Optical tests exercise separate routes. This launcher does not authorize a new late retry on ARC or Optical or advertise HD on their behalf. It does not change inputs, restart HDMI services or edit an EDID.

## Activation and shutdown

1. A future installer supplies an owner-only `c5-launcher` working directory on verified persistent storage and a private `bin` directory. The installed pair is `c5-supervisor` and the exact measured `earc_route-5.4.ko`. [Package verification](src/device/launcher/package.rs) checks ownership, modes, link count, lengths, image bytes and the running executable. The controller verifies the TV and makes a private RAM copy. The preexisting driver loader still requires the RAM location.
2. Explicit setup records the intended mode, lifecycle, firmware, driver digest and supervisor digest before requesting the single `tv.model.edidType` change. Successful readback of `TrueHD+dts` allows the transition from `pending` to `armed`. The model operation uses the original exact two-file checks. An unrelated or preexisting override cannot be adopted. There is no routine rewrite of that field at boot.
3. The [listener](src/device/driver/late/local/startup.rs) distinguishes a new signal from ordinary audio. A current HDMI clock alone is insufficient. The two processes independently reconstruct the live source and the same failed decoder request. A format change, later LG operation or different service invalidates old evidence. A quiet power-on start requires matching observations of the audio graph, receiver and profile.
4. The [independent owner](src/device/launcher.rs) claims the permission **before even the diagnostic load**. It performs the audit, requires a fresh controller confirmation and checks the candidate again. A changed session after claim cannot cause an automatic second attempt. The controller retries only the previously rejected decoder, using the same TV-local packet, mute and routing checks as the RAM trial.
5. The controller and owner exchange local heartbeats. The owner checks module identity, registrations, scope and DSP resets. The 25-second liveness check is local and does not limit the total time spent waiting for playback. The first-stream listener may wait indefinitely without consuming a permission.
6. Stop and disable requests defer retirement during busy playback. The owner waits for a quiet candidate, then requires at least 2.1 seconds of unchanged audio state and counters before removal. It verifies restoration evidence, module absence and audio health. Lost communication starts bounded cleanup. If safe retirement cannot be established the owner refuses to force removal and leaves the permission spent. A fresh boot may be needed.

## What survives a crash

The [state code](src/device/launcher/state.rs) uses owner-only regular files, directory-relative operations, an exclusive directory lock, non-replacing renames, directory synchronization and readback of the same record and inode. The record digest detects corruption. Trust in the installed files still comes from ownership and the package verification checks.

| Durable state | Meaning on the next invocation |
| --- | --- |
| No receipt | No permission and no authority to edit LG configuration. |
| `pending` | Preparation was interrupted. Block the load and check whether the owned model needs restoring. |
| `armed` | A compatible owner may attempt one claim. An unfinished claim before synchronization has not reached the driver. |
| `spent` | Never a load permission. After an interrupted attempt, allow only verified model recovery with no active module. |
| Disable request | Veto activation and renewal. After safe release, verify the original setting before retiring the receipt. |
| Invalid, stale or conflicting records | Refuse activation and avoid guessing ownership of configuration. Preserve evidence for review. |

With `once`, even success consumes the permission. With `recurring`, only an intentional stop followed by verified clean removal can renew a consumed permission. An unclean exit, timeout, unexplained loss of ownership or a disable request cannot renew it. A stop before the first attempt leaves the unspent permission intact. Regular polling and codec changes perform no state writes. Consuming and renewing a permission changes filesystem metadata.

The first integration must establish when webOS can request clean shutdown while a quiet graph is still observable. If it kills the service without that handoff, the next fresh launch stays off after a prior load. The control path cannot unfreeze the kernel, promise a particular filesystem result after physical power loss or restore the original EDID before a source reads it. A still-active snapshot could also preserve live execution. No assumption depends on a unique boot ID.

## Audio already playing at startup

One stock restart with Quick Start+ off placed the initial PCM decoder request at 18.028 s and the end of the empty Homebrew job list at 31.06 s. The difference was 13.032 s. A DTS rejection at the same time would have left less than a second to finish the old checks.

Each process now takes its own [early observation](src/device/driver/late/local/startup/opening.rs) before the expensive image checks. Each must see the actual LG rejection while it is less than 14 seconds old. A timestamp supplied by another process cannot qualify. The first sample consumes the observation. The owner and controller check the current path independently after the diagnostic. The owner checks again after the controller confirms.

The initial observation can supply up to five seconds to finish validation, capped at 18 seconds from the rejection. It cannot shorten the existing 14-second allowance for ordinary playback. It cannot renew itself. The decoder slot, service generation, HDMI source and clock, profile, packet counters and link events must agree. A stopped clock, lost evidence, a newer LG decoder operation or a changed route disqualifies the old request. The 22-second log age bound still applies to the checks before decoder and mixer requests. The final read-only playback observation verifies the same logged pair and the current output without turning the age of the original failure into a playback error.

If the first observation is already too late, the launcher leaves the stream alone. It cannot make a source switch from PCM to DTS. A failed attempt after the one-use permission was consumed still requires normal recovery.

## Control interface

These are development entry points. They have not been run on the TV.

| Argument | Purpose |
| --- | --- |
| `--c5-launch-status` | Inspect the stored preference, receipt phase and outstanding request. This does not prove live audio. |
| `--c5-launch-arm` | Explicit setup with a preference and either `once` or `recurring`. This can write LG's saved model setting. |
| `--c5-launch` | Start the controller or reconcile a previous interrupted activation. No automatic restart loop. |
| `--c5-launch-stop` | Request a clean shutdown. A request alone never renews the permission. |
| `--c5-launch-disable` | Latch a veto. Restore the owned field immediately if idle or defer to the owner. |
| `--c5-launch-retire` | With the veto set and ownership verified, complete model rollback and clear the receipt before changing modes or removing the package. |

The owner entry point is internal. There is no app preference UI yet. Updating an installed binary changes the receipt identity. Complete retirement with the known build before replacing it.

## Offline validation

Linux tests run with `cargo test --locked --offline`. The [guard tests](src/device/launcher/tests.rs) use the actual owner loop, disposable directories, a test-only audio backend and, on native x86-64, real child processes. [Filesystem tests](src/device/launcher/state/tests.rs) cover simultaneous claimants, descriptor inheritance, replacement, stale or malformed records, vetoes and interruptions at each transition. [Listener tests](src/device/driver/late/local/startup/tests.rs) use the saved core-first, MA-first and already-running MA timing points, along with changed sessions and extended idle periods.

### Builder results

| Check | Result |
| --- | --- |
| Native Linux and ARMv7 under QEMU | 147 and 145 tests passed respectively. Two process-harness tests run on the native host only. Clippy passed with warnings denied for both targets. |
| Contention and process lifetime | 20 consecutive runs of all 18 launcher tests with 16 test threads passed. Explicit unlock prevents an inherited descriptor from prolonging a completed transaction. |
| Owner killed between diagnostic acknowledgment and confirmation | All three subsequent test processes skipped activation. |
| Controller heartbeat withheld with the pipe open | The test owner timed out in 25.05 seconds, called simulated removal and left all three subsequent starts blocked. |
| Earlier audio decision recordings | Both release builds returned the same 2,249 decisions for 19 recordings. Both stopped at the expected observation in all 34 fault cases. These are regressions for the shared audio logic. |
| ARM release | Statically linked ARM EABI5, 1,479,652 bytes. SHA-256 `eaceeada436d46bf3e73b13a8824aae59e25f82042fef5645f6880123ac9d36b`. |

The tests interrupt processes and simulate I/O failures around the claim. They do not cut power, emulate an eMMC controller or execute an LG kernel operation.

The measurements above describe the original offline build. The feature `boot-lab` adds a finite [test harness](src/device/launcher/boot_lab.rs) to the revised executable. It uses a separate one-use receipt in a private RAM directory and an independent model rollback process. The lab commands are excluded from normal builds. The production launcher still requires durable storage for its receipt.

## Delayed startup on the C5

On a running C5, a silent HDMI 3 bitstream reached LG's unsupported-codec and failed-start messages before either launch process observed the input. The test fixture used that timestamp to delay entry and the original identity to veto a different source. Both processes then reconstructed the rejection themselves. The temporary model value was saved and restored for each run. There was no startup job. The actual power-on and first-stream paths share the same late recovery logic.

| Revision | Policy | Source | Entry after rejection | Last pre-load check after rejection | eARC after entry |
| --- | --- | --- | ---: | ---: | ---: |
| Initial | Power-on | DTS core | 13.033 s | 17.494 s | 6.093 s |
| Initial | First stream | DTS-HD MA | 13.032 s | 17.353 s | 5.968 s |
| Revised | First stream | DTS core | 13.283 s | 17.286 s | 5.551 s |
| Revised | Power-on | DTS-HD MA | 13.283 s | 17.282 s | 5.597 s |

The first core run left only 0.14 seconds before the old age check at the end of the read-only playback observation. The revision separates that check from authorization and overlaps the two post-diagnostic reads. The owner still checks again after confirmation. Each revised run waited an extra 250 ms. The second process observed the failure at 13.642 s and 13.652 s. The smaller margin before first observation would be refused was **348 ms**. Boot load and scheduler variation remain unmeasured.

All four runs had one decoder start, one accepted status event, the expected eARC callback and at least six seconds of continuous output with a stable underflow counter. The output transport was 48 kHz for core and 192 kHz for MA. The test used silent tracks and did not measure receiver lock or audible onset. Each run retired the driver after the source stopped, left the one-use receipt spent before cleanup, restored the two configuration hashes and all four profiles, and verified stereo PCM. The PCM check allows either decoder slot on the measured input, with an unchanged assignment and the other decoder idle.

Both normal and lab builds passed Clippy and 151 native tests plus 149 ARM tests under QEMU. Both matched 2,249 earlier decisions across 19 recordings and rejected 34 injected failures. The C5 also reproduced all 2,249 decisions using the revised lab executable. The default ARM binary was 1,481,540 bytes, SHA-256 `1c3d296011442481d23b63a25a8af564369b1fb76b11510b1f04c260485d4790`. The revised lab build used for live playback was `0fcb569ae9947fe1179915e30b983644fd05c0793f9dca18db5cc9eb1ee753e2`.

## Real Homebrew job timing

We ran the [one-use Rust observer](examples/startup_once.rs) on three separate orderly restarts with Quick Start+ off, HDMI 3 selected, eARC on and the model left at `TrueHD`. The source sent silent audio across the restart. For the encoded controls it sent the bitstream even though the stock EDID did not offer DTS. There was no DTS driver, supervisor, model change or HDMI service restart in these controls.

The observer samples `CLOCK_BOOTTIME` on entry to `main`. It checks the job's path, owner, mode, single link and identity against the running image. It removes its own entry, syncs the directory and records a second timestamp. It writes one exclusive report to tmpfs and exits. Each run required separately staging the executable. This tests real scheduling and self-removal. It does not exercise the launcher's receipt or its independent owner.

| Source | LG event during boot | Job entry | Event to entry | Removal and sync | Output observed |
| --- | --- | ---: | ---: | ---: | --- |
| PCM, 48 kHz | Selected PCM decoder at 18.239 s | 32.367 s | 14.128 s | 1.843 ms | Stereo PCM |
| DTS core, 48 kHz | HDMI type changed to DTS at 18.992 s | 30.468 s | 11.476 s | 4.614 ms | Zero channels reported |
| DTS-HD MA, 192 kHz transport | HDMI type changed to DTS_HD at 18.619 s | 32.048 s | 13.428 s | 8.973 ms | Zero channels reported |

The two encoded events are **HDMI format detections**. The audio output service continued to report no input codec. Core had a brief PCM start and stop before DTS detection. Neither log showed the unsupported DTS codec and failed decoder start required for a retry. There is no measured rejection age for either boot. The job entry times varied by 1.899 s. The PCM interval alone exceeded 14 s, so the earlier empty-directory estimate cannot guarantee a timely observation. The launcher still requires both processes to observe a genuine rejection within 14 s.

Homebrew's failsafe marker was present at all three entries and observed clear at 42.98, 41.23 and 42.10 s respectively. The DSP reset count and restart counters for the monitored services stayed at zero. The original HDMI 1 profile returned after selecting that input. We verified stereo PCM, returned to HDMI 3, removed the RAM report and compared all four EDID readbacks, both configuration databases, the EDID cache and Homebrew's startup script with the baseline. All eight hashes matched and the job directory was empty.

The timing example passed Clippy with warnings denied and its filesystem test on native Linux and ARMv7 under QEMU. The tested ARM image was 345,620 bytes, SHA-256 `08cc6c01368ca8a5517611aa7c0a5cd7e6247e9a67abdc1400dbfa84d6c0c283`.

## Startup with TrueHD+dts

We saved the single model setting once, verified the new file and kept it through two orderly restarts. Both used the same timing executable, silent tracks and eARC path as the stock tests. Neither the custom audio module nor the launcher ran. The source's hardware playback counter kept advancing through HDMI reconnection. The C5 identified each input and LG requested a decoder. The kernel rejected the codec, then logged a failed Start on the same task and decoder slot. The eARC readbacks showed an active link with zero channels. An unsupported-audio notification was observed during the core trial.

| Source | HDMI detection | First failed Start | Observer entry | Age at entry | Remaining to 14 s |
| --- | ---: | ---: | ---: | ---: | ---: |
| DTS core | 18.360895 s | 18.362104 s | 30.250086 s | 11.887982 s | 2.112018 s |
| DTS-HD MA | 18.813832 s | 18.814511 s | 30.296271 s | 11.481760 s | 2.518240 s |

**Core had two requests.** The source initially reread the old profile, then saw the full DTS profile following another link interruption. LG reported `NO_AUDIO` at 31.411292 s, just 1.161206 s after job entry. A decoder Stop at 31.486606 s invalidated the original pair. LG detected DTS again at 34.674822 s and a new Start failed at 34.675543 s. On the second restart the MA source already had the full profile and read it again after reconnecting. There was one MA rejection through the 48.72 s log sample. These runs differed in initial profile. They do not establish a codec-specific difference.

The [regression test](src/device/driver/late/local/startup/opening.rs) replays normalized pairs at the measured times. It supplies a synthetic earlier log record to model an intact history and checks that missing coverage fails. It checks the strict 14 s cutoff, invalidation at Stop and selection of the second core rejection after signal loss. The native and emulated ARMv7 suites passed 152 and 150 tests respectively. Formatting and Clippy passed. No production timeout or activation rule changed.

Observer entry is the earliest opportunity measured here. The production controller and owner each need their own successful observation. A new decoder operation can disqualify the evidence even sooner than the age cutoff. If the owner has already spent its permission, the second request cannot authorize another attempt. The next measurement should run both observation paths without inserting a driver or spending a permission. Check when each sees the final HDMI profile, which request it would select and whether that request survives validation.

Both jobs removed themselves. After restoring `TrueHD`, two HDMI profiles still offered DTS. A stock restart with an empty job directory and input selection restored the four original EDIDs. The source independently read the original HDMI 3 profile. Both configuration files, the cache and the Homebrew script matched the baseline. We verified 48 kHz stereo PCM over eARC, zero DSP resets and no automatic restarts of the monitored audio and HDMI services.
