# Rust launcher and independent boot guard

**Development implementation for the C5 on 33.31.69.** Both launcher policies passed [automatic shutdown and wake in Active Standby](#automatic-shutdown-and-wake), [recurring startup after a clean stop](#recurring-startup-after-a-clean-stop) and earlier [one-use startup trials](#one-use-launcher-on-the-actual-c5). The startup package was removed after testing. A permanent installation and shutdown through a full power cycle remain unverified.

## Event-based startup under evaluation

Cargo now enables `event-startup` by default. Both formats passed [earlier short trials on the C5](#event-based-trials-on-the-c5) in both loading modes. Use `--no-default-features` for offline comparison with the [earlier timing policy](https://github.com/mihir-io/LG-C5-DTS-Passthrough/commit/e46335702d97efc12b36b93b9042cd5e42333c82). The [management backend](MANAGEMENT.md) rejects installation from the comparison or `boot-lab` build. Compiling the release never arms it.

### Proving the request is still current

The [event reader](src/device/driver/late/local/continuity.rs) reconstructs the following ordered sequence from LG's kernel log.

1. The active external-input service reports the selected HDMI port changing to type 4 for core or 202 for HD. The physical socket maps to the measured C5 driver index. Service activation must precede the signal.
2. LG rejects codec 48 or 51, respectively. The observed dynamic range control message may precede that rejection.
3. The same service thread reports a failed Start on the expected decoder slot. A later decoder operation by the service or a changed HDMI mode invalidates this request, even when the next request uses the same codec and slot.

Each process builds its own identity from the service generation, port, slot, codec, event timestamps and task IDs. The controller and owner must agree. The live checks still require the input, receiver, EDID, decoder state and advancing audio and video packet counters to agree. Each retry operation rechecks the retained request. Truncation that removes the sequence, an observed log gap or an intervening transition blocks that request. There is no fallback to the age test when event mode is enabled.

The event path compares service activation and kernel event timestamps only on the qualified boot path with no recorded kernel suspend and consistent boot and monotonic clocks. It cannot establish continuity through deep suspend. A log can also rotate before the first observation. The parser tests with long simulated delays preserve the events explicitly. Real log retention remains a separate question.

### What still uses a timer

| Decision | Earlier timing policy | Event-based default |
| --- | --- | --- |
| Identify a rejected request | Pair the errors within 150 ms, require initial observation before 14 s of age | Require the ordered HDMI, codec and slot events from the same live service |
| Load and retry | Startup verification bounded by 18 s, individual writes require the original request within 22 s | Revalidate the same request and current signal. No age cutoff on that request |
| Decide on route refresh | Check stable fallback or wait up to 1.25 s before examining the route | Confirm the same muted fallback with progressing HDMI packets. A partial routing event forbids refresh |
| Verify output | Wait 950 ms before the observation series | Require active unmuted decoding, accepted routing and eARC passthrough before observing stability. Verify the corresponding LG callback at the end |
| Communication, stalls and removal | Bounded command and process waits, packet sampling, callback correlation and quiet retirement | Same protections. A 3 s route or output timeout stops the operation. Expiry cannot trigger a write |

The mixer still requires a current snapshot less than 350 ms old and a retry within 11 seconds of **beginning the recovery operation**. Neither limits how late a source can start playing. The 25 s heartbeat detects an unresponsive peer. The 2.1 s quiet interval protects driver removal. The 140 s automatic stop applies only to the one-use test harness.

The regression suite includes retained LG event rows from core and MA startup, the core link interruption and reacquisition, and simulated delays through 600 s. Negative cases cover changed slots, ports, threads, service restarts, truncated history, malformed or superseded events, sleep and partial routing. The old recording replay exercises playback decisions separately from these new startup tests.

The final event build passed 162 native and 160 emulated ARM unit tests under the lab configuration. The default build passed 161 native unit tests. Clippy passed with and without the feature. Native, emulated ARM and on-device replays reproduced all 2,249 decisions from 19 recordings. Both builder targets rejected all 34 fault injections. Separately, the Rust output checker matched the five captured eARC sequences from boot, later playback and wake. For each sequence it rejected the wrong slot, omission of any of the three events, duplicate acceptance and a mismatched callback interval. Those checks used recorded events and did not activate a driver.

### Event-based trials on the C5

The following four one-use trials used the same ARMv7 supervisor with `boot-lab,event-startup`, SHA-256 `0808de43e10b079e5af605a6f4fbab577e0e74ead97c44b127f03f32a2d1a2fb`. All used HDMI 3, bitstream input, Pass Through and eARC with Quick Start+ off. For power-on the source kept offering the encoded stream across a software restart. For first-stream both processes waited through stereo PCM with the driver absent and permission unspent. The source then changed to the encoded stream.

| Loading mode | Stream | Launcher entry | LG failed Start | eARC callback | Rejection to callback | Stable sample span |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Power-on | Core | 31.109 s | 18.946 s | 38.086 s | 19.140 s | 15.5 s |
| Power-on | HD MA | 32.412 s | 18.522 s | 38.519 s | 19.996 s | 19.1 s |
| First-stream | Core | 32.418 s | 72.300 s | 78.070 s | 5.770 s | 10.8 s |
| First-stream | HD MA | 30.284 s | 72.973 s | 78.810 s | 5.837 s | 24.1 s |

Entry, failed Start and callback use seconds since kernel boot. In power-on mode the launcher started after the stream was rejected. Entry to output took 6.976 s for core and 6.106 s for MA. During MA startup the two processes first sampled the rejected request at ages 14.057 and 14.193 s. Both would have missed the previous 14 s limit. The final preactivation check also ran after the old 18 s limit.

Each trial spent one permission, loaded one driver, accepted one decoder Start and produced the matching HD status event, format setter and eARC callback. Core used event 5 at 48 kHz with two transport slots. MA used event 7 at 192 kHz with eight. The driver identity and underflow counter stayed unchanged between the two encoded samples in each row. The underflow count could increase during a format transition. No DSP reset occurred. Silent samples establish TV output timing only. Receiver lock, audibility, recurring startup and deep suspend remain separate questions.

**Why the HD audit changed.** On the preliminary build the first MA request after PCM failed the renderer audit and the owner restored `TrueHD` without activating passthrough. A single allocated renderer showed `bypass-pipeline=1 pcm-bypass=0`. MA at boot had shown both flags clear. The [reader](src/device/driver/late/local/continuity.rs) now binds the extra case to a completed PCM Start and Stop on the same input and decoder within the service generation. It allows the observed intervening DEFAULT to NO_AUDIO transition. Both processes include the stop identity in the ticket and recheck the retained history. The [audit](src/device/driver/idle.rs) also requires the encoder and peer renderer to be absent, both decoders stopped and PCM bypass off. A missing PCM history cannot justify this extra path. The successful repeat reproduced the original flags. No kernel change was required.

**Separate delayed core test.** Before that adjustment, a driver-free observer saw an initial rejection at 18.859 s superseded by signal loss at 31.593 s and Stop at 31.732 s. Both observers selected the later failure at 35.056 s. With the source held steady, the one-use first-stream launcher was deliberately delayed to 65.149 s. Its two samples were 30.227 and 30.395 s old. Output followed at 70.857 s, 5.709 s after launch. This tests a retained request beyond the previous limits. No assumption about minimum kernel log retention follows.

**Cleanup.** Each successful run returned to PCM for quiet release and restored the original factory configuration hash. After removing the temporary package and restarting stock on HDMI 3, the active source saw its original EDID. HDMI 1 still held a different profile until it was selected once. Back on HDMI 3 all four EDIDs, both configuration databases, the menu cache and the Homebrew startup script matched baseline. No test job, supervisor or driver remained. Stock stereo PCM at 48 kHz passed.

## Recurring startup after a clean stop

Each policy completed two consecutive software restarts with a single temporary setup. The first boot played DTS core and the second played DTS-HD MA. The host supplied silent tracks on HDMI 3 and requested Stop after returning to quiet PCM. It waited for the owner to release the module and finish before requesting the next restart. **There was no new grant, model change, file transfer or startup job installation between boots in a pair.** The TV retained `TrueHD+dts` across that boundary. The HDMI input used bitstream, Pass Through and eARC with Quick Start+ off.

| Mode | Boot | Stream | Launcher entry | Relevant LG rejection | eARC callback | Rejection to output |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| Power-on | 1 | DTS core | 30.680 s | 34.256 s | 41.797 s | 7.541 s |
| Power-on | 2 | DTS-HD MA | 32.410 s | 18.464 s | 38.722 s | 20.258 s |
| First-stream | 1 | DTS core | 30.215 s | 77.646 s | 83.416 s | 5.769 s |
| First-stream | 2 | DTS-HD MA | 30.706 s | 71.700 s | 77.363 s | 5.662 s |

Entry, rejection and callback are seconds since kernel boot. The endpoint is the C5 output callback. Silent samples cannot establish receiver lock or listening delay.

* On the first power-on start, the source saw the stock EDID before a link transition and the full DTS profile. The first rejection at 18.612 s was superseded. The supervisor acted on the replacement only. Entry to output was 11.118 s including renegotiation. On the second power-on boot the initial observations were 14.118 and 14.285 s old. The same request still qualified and output followed 6.312 s after launch.
* Both first-stream boots reached 48 kHz stereo PCM with the two processes listening, no module present and the receipt still armed. Only the later encoded track caused a claim. MA reproduced the qualified pipeline flag after PCM.
* Each boot showed one claim, one driver activation, one accepted Start, no DSP reset and the expected event, format setter and output callback. Core used event 5 at 48 kHz and MA used event 7 at 192 kHz. The underflow counter stayed constant across the two encoded samples on each boot, 10.7 to 12.6 seconds apart. Transition counts can differ. An unrelated `update.service` failure ended before launcher entry on one boot. It returned to success on the next and stock boots.

### Separating the boot count from permission to load

The [lab entry](examples/trial/entry.rs) advances a single checked job from the pair name to the final name with a non-replacing rename and directory sync. The final invocation unlinks and syncs before handing off. In both cases the [bounded wrapper](src/device/launcher/trial.rs) uses the existing supervisor and owner. The entry cannot issue a permission. A lab-only 180 s timeout requests Disable if still running. It cannot grant another start. There is no timeout of that kind in normal operation.

The test compared file identities and digests across the boundary. The same receipt moved from armed to spent on claim and back to armed after verified clean removal. The second boot claimed it again. Disable then left it spent, restored `TrueHD` and prevented another ordinary launcher invocation from touching the driver. Retirement removed the disabled record. The two policies were tested separately with a new setup for each.

These two-boot runs verify the explicit Stop path. The [next trials](#automatic-shutdown-and-wake) let the owner recognize the power transition independently.

### Build and rollback

The lab ARMv7 binary with `boot-lab,event-startup` had SHA-256 `a5da363de7475b067b19e451956988a94403e30d3d03dec5abf3cb8dd0abbd16`. Clippy passed. The lab suites passed 163 native and 161 emulated ARM unit tests plus the example tests. Both builds and the TV reproduced 2,249 decisions from 19 playback recordings. The builder runs rejected all 34 injected faults.

After removal a stock restart cleared the active source's cached offer. HDMI 1 required one selection to return to its initial profile. All four EDIDs, both configuration files, the menu cache and Homebrew startup script then matched the initial hashes. The HDMI 3 source independently read its original EDID. Stereo PCM passed at 48 kHz. No startup entry, package, receipt, supervisor, test report or kernel module remained.

## Automatic shutdown and wake

On HDMI 3 with eARC, Pass Through, bitstream input and Quick Start+ off, the C5 removed the driver during Active Standby and recovered the same continuously transmitted stream after wake. LG's power service accepted a power-off request with reason `remoteKey`. Network wake followed about 16 seconds later. The power log shows roughly 18.8 seconds between Active Standby and Active. There was no Stop request, playback restart, input switch or HDMI service restart across either sleep interval.

| Mode and silent source | Driver before → after | Standby to renewed permission | New LG rejection to eARC | Active to eARC |
| --- | --- | ---: | ---: | ---: |
| Power-on, DTS core | 34275 → 34410 | 5.875 s | 9.429 s | 6.655 s |
| First-stream, DTS-HD MA | 34438 → 34753 | 5.890 s | 8.984 s | 6.296 s |

Both traces show a clean gate restoration, unload, renewal, a fresh owner, one new Start and one accepted output event. Core reached event 5 at 48 kHz and MA reached event 7 at 192 kHz. The underflow counters moved during transitions and were unchanged across the two post-wake observations. No DSP reset occurred. First-stream also waited through stereo PCM without loading. The measurements stop at the C5 output callback. The source was silent and acoustic delay is unknown.

### Where the wake time went

| Interval in the MA trial | First request while awake | Same source on wake |
| --- | ---: | ---: |
| LG rejection to launcher wake readiness | Already listening | 3.203 s |
| Ready to controller candidate, measured from rejection when awake | 0.851 s | 1.608 s |
| Candidate to driver active | 3.231 s | 2.644 s |
| Driver active to eARC callback | 1.544 s | 1.529 s |
| **Rejection to eARC callback** | **5.626 s** | **8.984 s** |

The wake rejection occurred at 110.758 s, while LG was still resuming. The power service reported Active at 113.447 s. The controller saw a healthy route at 113.961 s, selected the candidate at 115.568 s and saw a new driver at 118.213 s. The callback followed at 119.742 s. The first two observations overlap between processes. The earlier 4.49 s RAM listener measurement also started at rejection on an awake TV. These are individual trials. They cannot show how much of the difference comes from scheduling, staging or the added checks.

### When renewal is safe

1. The [standby monitor](src/device/driver/late/local/startup/shutdown.rs) runs for recurring `event-startup` after activation. It requires completed Active Standby with no transition in progress, at least one bound HDMI slot, every open decoder stopped and muted, a muted return path and a quiet optical output. An unused peer must have the entire closed and unbound signature. The HDMI clock can remain live.
2. The hardware and driver counters must stay unchanged for at least 2.1 s. A missing sample, changed identity, wake transition or sampling gap over 2 s restarts the check. The owner checks again immediately before retirement. It verifies the original gate words, module absence and audio health after removal.
3. The [controller and owner](src/device/launcher.rs) acknowledge release. Only the owner can renew the recurring permission. It checks the current request again, and its [state transition](src/device/launcher/state.rs) does not create a Stop file. Loss of the acknowledgement before renewal leaves the receipt spent. The controller waits for a healthy Active state before staging another owner.
4. For an unchanged HDMI mode, the final controller keeps a RAM checkpoint of the verified request, residence time and confirmed release. The next ticket must match the service generation, HDMI mode, reader, port, slot, codec and previous failed Start. A main-thread Stop must fall between residence and release. A new request and failed Start on the expected slot must follow release. A new HDMI mode can qualify independently. No handoff data is saved to flash or passed to the new owner as an instruction.

### Why early runs failed

The initial monitor required mute on a decoder LG had never opened. The owner kept the existing driver, so that run did not demonstrate retirement. The next build unloaded successfully but declined the retry when it saw idle PCM reports between Stop and removal. The subsequent core run passed. MA repeated the stopped-slot report three times, defeating a parser that expected one fixed sequence. The final build recovered with all three reports present. The [reader](src/device/driver/late/local/continuity.rs) treats recognized idle reports as observations, in any order or count. They cannot prove removal. Missing required events, inconsistent counters or a changed request still block recovery.

**Evidence boundary.** The core pass used ARM binary `a87dd3478cfe1c196bc14842e6321383354f96b0ed6c32fe8ec22b9ee6c3f4de`. The MA pass used `ec448d2217e512d90aa19b5171d0c1d56135ef24cd4d2def4b0a0581442d7cd1` with the RAM checkpoint and duplicate handling. The latter ran the core trace in unit tests. A second hardware core run on that exact build is outstanding. The final lab build passed 168 native and 166 emulated ARM unit tests, the example suites and Clippy. Native, ARM and TV runs matched all 2,249 playback decisions across 19 recordings. Both builder targets rejected the 34 fault cases. Playback replay is separate from the new shutdown tests.

**Remaining dependencies.** The supervisor reads live power, clocks, decoder state, counters and service identities. It still needs kernel history for the original LG rejection, later request identity, driver audit, restoration and output corroboration. The final checkpoint cannot establish continuity after process loss. A full shutdown needs a fresh launcher invocation and valid permission. A recorded kernel suspend blocks event-based late recovery for that boot, even for a later request. This requires separate qualification. The tests did not install a permanent job or interrupt a write.

**Final stock check.** After Disable, retirement and package removal the stock C5 rebooted. Selecting HDMI 1 once refreshed its cached offer. HDMI 3 then delivered 48 kHz stereo PCM. The four EDIDs, two configuration files, menu cache and Homebrew startup script matched baseline. The source independently read its original EDID. The launcher, driver, test reports, permission and startup entry were absent, `TrueHD` was restored and Quick Start+ remained off.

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

1. The [installer](src/device/launcher/app/files.rs) supplies an owner-only `c5-launcher` working directory on verified persistent storage and a private `bin` directory. The installed pair is `c5-supervisor` and the exact measured `earc_route-5.4.ko`. [Package verification](src/device/launcher/package.rs) checks ownership, modes, link count, lengths, image bytes and the running executable. The controller verifies the TV and makes a private RAM copy. The existing driver loader still requires the RAM location.
2. Explicit setup records the intended mode, lifecycle, firmware, driver digest and supervisor digest before requesting the single `tv.model.edidType` change. Successful readback of `TrueHD+dts` allows the transition from `pending` to `armed`. The model operation uses the original exact two-file checks. An unrelated or preexisting override cannot be adopted. There is no routine rewrite of that field at boot.
3. The [listener](src/device/driver/late/local/startup.rs) distinguishes a new signal from ordinary audio. A current HDMI clock alone is insufficient. The two processes independently reconstruct the live source and the same failed decoder request. A format change, later LG operation or different service invalidates old evidence. A quiet power-on start requires matching observations of the audio graph, receiver and profile.
4. The [independent owner](src/device/launcher.rs) claims the permission **before even the diagnostic load**. It performs the audit, requires a fresh controller confirmation and checks the candidate again. A changed session after claim cannot cause an automatic second attempt. The controller retries only the previously rejected decoder, using the same TV-local packet, mute and routing checks as the RAM trial.
5. The controller and owner exchange local heartbeats. The owner checks module identity, registrations, scope and DSP resets. The 25-second liveness check is local and does not limit the total time spent waiting for playback. The first-stream listener may wait indefinitely without consuming a permission.
6. Stop and disable requests defer retirement during busy playback. The owner waits for a quiet candidate, then requires at least 2.1 seconds of unchanged audio state and counters before removal. It verifies restoration evidence, module absence and audio health. Lost communication starts bounded cleanup. If safe retirement cannot be established the owner refuses to force removal and leaves the permission spent. A fresh boot may be needed.

## What survives a crash

The [state code](src/device/launcher/state.rs) uses owner-only regular files, directory-relative operations, an exclusive directory lock, non-replacing renames, directory synchronization and readback of the same record and inode. The record digest detects corruption. Trust in the installed files still comes from ownership and the package verification checks.

| Durable state | Meaning on the next invocation |
| --- | --- |
| No activation record | No automatic load or automatic configuration change. An explicit uninstall still checks the saved original in the separate [installation receipt](MANAGEMENT.md). |
| `pending` | Preparation was interrupted. Block the load and check whether the owned model needs restoring. |
| `armed` | A compatible owner may attempt one claim. An unfinished claim before synchronization has not reached the driver. |
| `spent` | Never a load permission. After an interrupted attempt, allow only verified model recovery with no active module. |
| Disable request | Veto activation and renewal. After safe release, verify the original setting before clearing activation state. The installation receipt survives disable. |
| Invalid, stale or conflicting records | Refuse activation and avoid guessing ownership of configuration. Preserve evidence for review. |

With `once`, even success consumes the permission. With `recurring`, renewal requires verified clean removal after an intentional Stop or the [acknowledged standby handoff](#automatic-shutdown-and-wake). An unclean exit, timeout, unexplained loss of ownership or a disable request cannot renew it. A stop before the first attempt leaves the unspent permission intact. Regular polling and codec changes perform no state writes. Consuming and renewing a permission changes filesystem metadata.

If a full shutdown kills the service before renewal, the next fresh launch stays off after a prior load. The control path cannot unfreeze the kernel, promise a particular filesystem result after physical power loss or restore the original EDID before a source reads it. A still-active snapshot could also preserve live execution. No assumption depends on a unique boot ID.

## Audio already playing at startup with the earlier timing policy

One stock restart with Quick Start+ off placed the initial PCM decoder request at 18.028 s and the end of the empty Homebrew job list at 31.06 s. The difference was 13.032 s. A DTS rejection at the same time would have left less than a second to finish the old checks.

Each process now takes its own [early observation](src/device/driver/late/local/startup/opening.rs) before the expensive image checks. Each must see the actual LG rejection while it is less than 14 seconds old. A timestamp supplied by another process cannot qualify. The first sample consumes the observation. The owner and controller check the current path independently after the diagnostic. The owner checks again after the controller confirms.

The initial observation can supply up to five seconds to finish validation, capped at 18 seconds from the rejection. It cannot shorten the existing 14-second allowance for ordinary playback. It cannot renew itself. The decoder slot, service generation, HDMI source and clock, profile, packet counters and link events must agree. A stopped clock, lost evidence, a newer LG decoder operation or a changed route disqualifies the old request. The 22-second log age bound still applies to the checks before decoder and mixer requests. The final read-only playback observation verifies the same logged pair and the current output without turning the age of the original failure into a playback error.

If the first observation is already too late, the launcher leaves the stream alone. It cannot make a source switch from PCM to DTS. A failed attempt after the one-use permission was consumed still requires normal recovery.

## Control interface

The app uses the [management operations](MANAGEMENT.md#local-service-contract). The lower-level entries below are for engineering use. The recurring trials used the normal control operations and a bounded lab wrapper around the supervisor.

| Argument | Purpose |
| --- | --- |
| `--c5-launch-status` | Inspect the stored preference, receipt phase and outstanding request. This does not prove live audio. |
| `--c5-launch-arm` | Explicit setup with a preference and either `once` or `recurring`. This can write LG's saved model setting. |
| `--c5-launch` | Start the controller or reconcile a previous interrupted activation. No automatic restart loop. |
| `--c5-launch-stop` | Request a clean shutdown. A request alone never renews the permission. |
| `--c5-launch-disable` | Latch a veto. Restore the owned field immediately if idle or defer to the owner. |
| `--c5-launch-retire` | With the veto set and ownership verified, complete model rollback and clear the receipt before changing modes or removing the package. |

The owner entry point is internal. The [webOS app](../webos/README.md) offers both policies under Startup. Updating an installed controller changes the receipt identity. Complete retirement with the known build before replacing the controller.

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

Observer entry is the earliest opportunity measured here. The production controller and owner each need their own successful observation. A new decoder operation can disqualify the evidence even sooner than the age cutoff. If the owner has already spent its permission, the second request cannot authorize another attempt.

Both jobs removed themselves. After restoring `TrueHD`, two HDMI profiles still offered DTS. A stock restart with an empty job directory and input selection restored the four original EDIDs. The source independently read the original HDMI 3 profile. Both configuration files, the cache and the Homebrew script matched the baseline. We verified 48 kHz stereo PCM over eARC, zero DSP resets and no automatic restarts of the monitored audio and HDMI services.

## One-use launcher on the actual C5

The job removed its own entry before starting either Rust process. Each trial used an explicit one-use permission. The time limit requested an ordinary stop after 140 seconds. A busy path still had to become quiet. These jobs exercised the measured HDMI 3 to eARC route on firmware 33.31.69. Playback used silent verified signals.

### Observation and interruption

* With insertion disabled, both processes discarded the old core request across an HDMI profile change. They agreed on the rejection at 34.678021 s and completed the checks at 38.152359 s. No permission was consumed.
* The original lookback missed MA when the kernel no longer retained the beginning of an 18 s log. The revised reader requires coverage of the entire 14 s eligible interval plus 150 ms for the preceding codec event. The 18 s activation and 22 s retry bounds still apply. One observer run reached the last check with just 39 ms remaining.
* An intentional exit after the durable claim left a spent permission and no driver. A fresh launch skipped insertion, restored the original model and left the permission spent. This exercises process interruption before insertion. A power cut during a write and a frozen kernel are outside the test.

### Driver results

At first boot LG had created renderer 1 for decoder 1 and had no renderer 0. The diagnostic identified the missing peer explicitly in its block table. The new check admits this shape only after a proven rejection, with the peer closed, both decoders stopped, the matching renderer present and the stock output, mixer, clock and bypass state verified. If the peer's record is simply missing, the check fails. The quiet path is unchanged.

| Signal at startup | Observation on the TV |
| --- | --- |
| Stereo PCM, power-on | Resident at 36.545 s. Later core and MA were accepted once each. Event 5 led to a 2-slot 48 kHz callback and event 7 to an 8-slot 192 kHz callback. PCM returned after each. The timed stop completed at 175.424 s. |
| Stereo PCM, power-on repeat | Resident at 36.528 s. Same two processes and driver after 31 s of Active Standby with Quick Start+ off. The kernel suspend counter stayed at zero. MA sent after wake reached the 192 kHz callback. Disable retired the driver on PCM and restored the model. |
| Already sending MA, first-stream | One attempt missed the second independent observation. A fresh core request later reached the audit with the renderer bypass pipeline set and was declined. On a separate boot MA was rejected at 18.919474 s. The last check was 17.490607 s later. Activation at 36.556106 s led to the 192 kHz callback at 38.166004 s. One start and one acceptance, followed by quiet stop. |

The summary field `[EARC] Channel_num` read zero during valid encoded output. For each format we paired the matched decoder and status event with LG's non-PCM format setter and subsequent ARC callback. The channel counts describe transport slots. The muted receiver supplied no audible timing measurement.

### Overlapping the two observations

The controller took its first read while preparing the RAM copy. The owner independently reconstructed an already failed request while the controller checked its own snapshot. The owner could reuse its own result once for less than one second. A matching ticket and fresh checks still preceded the claim, diagnostic and activation. Neither process could set the other's clock.

On this build, two independently observed core failures had the renderer's pipeline flag set and PCM bypass clear. MA had both flags clear. The single-renderer check binds those observed combinations to the original codec. It rejects the opposite combination, PCM bypass, a nonempty peer or an ambiguous graph. There was no change to the C driver.

| Policy and source | Failed Start | Later of two observations | Final check | eARC callback | Rejection to output |
| --- | ---: | ---: | ---: | ---: | ---: |
| First stream, core already playing | 18.675813 s | 32.647396 s | 36.560555 s | 38.311697 s | 19.636 s |
| Power-on, MA already playing | 19.028819 s | 32.665255 s | 36.600754 s | 38.410902 s | 19.382 s |
| First stream, PCM first then core | 71.802656 s | Fresh request | 75.903605 s | 77.440471 s | 5.638 s |

The last trial kept both processes running with no module during PCM. Core caused a single load. MA later reached the 192 kHz callback at 114.621960 s with the same module identity and the second acceptance. During the power-on trial a Disable request left MA running until stable PCM permitted verified release. No DSP reset was observed.

**Limits of this result.** The core startup had 28 ms remaining at observation and 115 ms at final verification. MA had 364 ms and 428 ms. Earlier boots missed these limits. The unsupported-audio notification can precede recovery. The evidence supports the route on this build, with no guarantee of startup timing or receiver lock.

The ARM lab supervisor tested here had SHA-256 `84fed2172857c2ec2d89e908274ec3a47b8ef4ac794efe6b354dfb16017d5ae7`. Clippy, 154 native and 152 ARM unit tests passed, as did the examples. Native, emulated ARM and the TV agreed on 2,249 decisions from 19 recordings. Both builder targets rejected all 34 injected faults. After retirement and a stock reboot all four EDIDs, the two configuration files, the cache and the Homebrew script matched baseline. The source confirmed the stock HDMI 3 profile and the TV passed stereo PCM at 48 kHz. Quick Start+ remained off.
