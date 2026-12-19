# Rust launcher and independent boot guard

**Offline implementation for the C5 on 33.31.69.** No installer, Homebrew job or systemd unit is included. No C5 participated in this validation. The C5 timings in [First playback](FIRST-STREAM.md) were measured with the earlier temporary program. The new loading path needs its own timing and wake tests.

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
3. The [listener](src/device/driver/late/local/startup.rs) distinguishes a new signal from ordinary audio. A current HDMI clock alone is insufficient. The two processes independently reconstruct the live source and the same failed decoder request. A format change, later LG operation or different service invalidates old evidence. The 14-second rejection age and moving 18-second search window are retained. A quiet power-on start instead requires matching observations of the audio graph, receiver and profile.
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

The next hardware step is an observation-only startup timing trace. Follow it with one-use activation trials, independent cold starts, a clean shutdown, a skipped second start and model rollback. Verify what the source actually read and what the C5 actually emitted before selecting recurring mode.
