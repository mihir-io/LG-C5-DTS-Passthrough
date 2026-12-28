# Managing DTS passthrough on a C5

**Release 0.1.29.** [Start on Boot](../webos/README.md#start-on-boot) is optional. Homebrew Channel runs the verified entry after starting its own SSH service. [The poll loop](src/device/launcher/polling.rs) checks all four physical HDMI images and the shared driver every two seconds while active. [The route planner](src/device/standalone/refresh/inputs.rs) handles repair and readback. The worker stays in recovery until [two fresh checks agree](../webos/README.md#how-the-watchdog-confirms-recovery-in-0126). Both paths share the same worker. Automatic startup requires a confirmed Homebrew invocation and ten seconds of SSH availability. Legacy receipts are retained for removal. Older hardware examples below are historical. Build with `--features lab` only for the separate experiment commands.

## Faster manual stop in 0.1.29

The worker listens for close-after-write notifications on its existing stop files during idle waits. It still reads and validates the receipt and stop request. If no notification is available, the regular two-second loop checks the request. The foreground controller retries the exclusive lock every 20 ms for up to 750 ms. If the worker still holds it, the app can retry after 3.5 seconds. A timeout grants no permission to unload.

All four manual HDMI writes remain serialized, with the return port last. Once the expected receiver and transmitter are back, the controller samples the four HDMI profiles during link confirmation. A lost or changed observation discards provisional evidence. The final readback and stock checks run after the link is verified.

In one app test with silent DTS-HD MA on HDMI 3 and eARC on HDMI 2, the driver released in 0.268 seconds. From the first logged disable request through verification of all four inputs, the operation took 16.481 seconds. The comparable 0.1.28 run took 20.430 seconds. These are individual observations on one setup. Background repairs still protect the active return link from a reset.

## Manual release in 0.1.28

The management UI writes an explicit disable request under the installation lock. Only the worker holding the matching activation receipt can use it. A partial write, ordinary stop, HDMI restoration record or failed startup still prevents new loading but cannot authorize interruption. If boot rollback is already pending, the app can request immediate removal without clearing the existing veto.

On its next pass the worker skips audio sampling, HDMI viewer closure and the quiet window for an explicit stop. It checks active power, the live module identity, DSP health, zero kernel references, mode, gate ownership and the absence of a separate app route. It requests normal kernel removal without a force flag. Recovery and replacement initiated by the watchdog still use the guarded path.

Removal requires confirmation that the module disappeared and restored the original gate words. A final format subscription or status event may overlap shutdown. A conflicting restoration record, missing success or duplicate unload fails verification. The app separately restores the saved model value and verifies all four HDMI profiles.

The offline tests reproduce the retained six-channel AC-3 decoder across a change to a PCM carrier. They exercise the decision to unload. Kernel callback timing and the actual display and sound interruption need hardware validation.

## Historical implementation and test records
**Experimental package for LG OLED77C5PUA, firmware 33.31.69.** The [webOS app and native service](../webos/README.md) use the [Rust controller](src/device/launcher/app.rs) for setup, both loading policies, diagnostics and removal. Read the [release requirements](https://github.com/mihir-io/LG-C5-DTS-Passthrough/releases/tag/v0.1.8) before installing. Earlier [hardware startup trials](LAUNCHER.md) used temporary jobs.
## Restoring the original HDMI setting

**Installation saves the TV's original `tv.model.edidType` before enabling DTS.** Uninstall asks LG to restore that exact value even if someone changed the field again, or if the user previously disabled DTS. If both stored and effective values already match the receipt, it skips the write. Version 1 admits only a verified `TrueHD` starting configuration. A missing or invalid receipt never grants permission to guess a value.

The [rollback implementation](src/device/launcher/app/model.rs) checks that the qualified system is running and the module and its owner have gone away. It reads the effective field from LG's configuration service and the saved field from the factory database. Known snapshots have pinned hashes. If unrelated fields changed, the fallback requires a single recognized string field in the parsed document. It uses `setConfigs` for this one key and checks both readings again. It never replaces a database, rolls back somebody's sound preferences or accepts an arbitrary key from the app.

A failed check leaves recovery information in place. The user can retry after the problem clears. An unreadable database, firmware change, lost receipt or unrecognized files may require investigation. Neither losing a file nor pressing Uninstall twice authorizes a forced unload.

### If the webOS app was removed first

[Homebrew Channel v0.8.0 delegates package removal to webOS](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.8.0/services/service.ts#L252-L272). That call provides no verified cleanup of our files outside its package. A running supervisor and saved DTS setting may remain. The design therefore supports this order of operations.

1. Reinstall the matching app through Homebrew Channel. The app must query **Status** before checking eligibility for a fresh install.
2. On detecting the existing installation, offer **Restore TV and uninstall** immediately. Do not offer to overwrite the installation record, re-enable the driver or capture the current setting as a new baseline.
3. Stop playback if requested. When the owner is busy, show **Waiting for driver release** and retry the same removal operation. A stop request alone does not prove removal.
4. Show completion only after verifying the saved setting and all four HDMI input profiles, then removing the owned files. Remove the app package through Homebrew Channel last. A connected HDMI source may retain the old audio offer until it rereads EDID.

A compatible replacement can examine the installed program as data and match its receipt even when the UI package changed. This assumes the same supported receipt schema, module fingerprint and configuration profile. Loading a different release requires a completed restore first. There is no background package monitor.

```mermaid
flowchart TD
    A[Open or reinstall app] --> B{Existing receipt?}
    B -->|No, clean| C[Check compatibility]
    B -->|Invalid or unexpected files| D[Show recovery details and offer support report]
    B -->|Valid| E[Show status and Restore TV and uninstall]
    C -->|Approved| F[Install disabled and record original]
    F --> G[Explicitly enable a loading mode]
    G --> E
    E --> H[Block new loads and request quiet release]
    H -->|Busy| I[Wait and retry removal]
    I --> H
    H -->|Released| J[Restore the saved field and read both copies]
    J -->|Unconfirmed| K[Keep receipt and show retry]
    K --> E
    J -->|Verified| N[Check all four live EDIDs]
    N -->|Unconfirmed| K
    N -->|Verified| L[Retire startup entry and remove verified files]
    L -->|Unexpected contents| D
    L -->|Complete| M[Remove the app package last]
```

## Version 0.1.9 cleanup

A later C5 uninstall exposed two gaps in the earlier checks. Both decoders were stopped and muted, but the HDMI source continued to send stereo PCM at 48 kHz. The owner stayed active while the manager had focus. Leaving the app allowed release. After removal, the saved and effective model were both `TrueHD`. HDMI 1 still offered DTS and DTS-HD. The other three ports matched the original captures.

### Releasing with the manager open

The [release check](src/device/driver/late/local/startup.rs) recognizes a second stopped graph. The manager must be in the foreground and the request must belong to the existing driver owner. Two distinct HDMI decoders must be open, stopped and muted. One retains stereo PCM and the other has an unknown codec with zero source channels. Slot order and source port can vary. The optical path must be closed. ARC must retain the pass-through label with stereo PCM type, and eARC must be on with the same PCM type and channel count.

On this graph the empty ARC output continued incrementing its underflow counter. Repeated observations require the counter and the source's audio and video InfoFrame counts to advance. A change to clock values, input generation, decoder graph, output configuration, optical counters or either checked EDID invalidates continuity. The existing 2.1-second release window still compares driver counters and the final sample. The new observation also checks the DSP reset count. This path never qualifies a new load, switches inputs or forces removal. Other release paths retain their previous underflow checks.

### Verifying the TV's published formats

The previous background stop could restore the model and finish without updating a source. When the app later requested removal with activation already cleared, it could skip the input refresh again. The earlier installation did not record which branch ran. In 0.1.9 the [controller](src/device/launcher/app.rs) verifies both configuration values and calls the [HDMI check](src/device/standalone/refresh.rs) on disable and uninstall, even with a cleared activation record or a compatible older receipt.

All four hardware EDIDs must parse, match their physical ports, have valid checksums, contain no DTS descriptors and match a second read. A repaired input must also match its full predicted digest. The controller derives that target by reversing the known audio edit on the current profile. It preserves unrelated video and timing data. The receipt stores the original model setting. It does not archive full HDMI profiles.

A background stop can restore the model and verify the four hardware profiles. Only a foreground app request can refresh an eligible connected source after the driver is gone. Enable skips the return port. Starting with 0.1.17, an explicit restore can [repair a stale active eARC port](src/device/standalone/refresh/return_audio.rs) after checking the other three. A disconnected or unsupported input is never pulsed. If any input remains stale or unreadable, retain the receipt and retry. A source may retain its cached copy until it rereads the TV.

## What the installer owns

The [layout code](src/device/launcher/app/files.rs) uses fixed paths under `/var/lib/webosbrew`. It checks ownership, permissions, file types and contents. The installer creates its own private directories and files without overwriting an existing deployment. It publishes the startup entry last. Neither the Homebrew base directory nor its shared `init.d` directory belongs to us.

| Resource | Purpose and removal rule |
| --- | --- |
| `c5-launcher/installation.json` | Private versioned receipt, mode 0600. Records the original field, expected enabled profile, reference hashes, named files, modes, directories, state files and temporary diagnostics. Kept across disable. Removed after verified restoration and cleanup. |
| `c5-launcher/bin/c5-supervisor` | Installed Rust controller, mode 0700. Must match the receipt. |
| `c5-launcher/bin/earc_route-5.4.ko` | Pinned C module, mode 0600. Stored until uninstall. Loading it needs separate authorization. |
| `init.d/41-c5-dts` | Executable copy of the same controller, mode 0700. No generated shell script or additional system service. Retired before deleting the pair. |
| `pending`, `armed`, `spent`, `stop`, `disabled` in `c5-launcher` | Mutable activation state, including the selected mode and requests to stop or disable. Separate from the installation receipt. |
| `c5-launcher/earc-restore` | Temporary private record for a pending return-port repair. Stores the physical port and hashes of the two EDID images and receiver descriptors. Blocks activation and final removal while verification is pending. |
| `.c5-dts-staging` and the temporary `startup` entry | Private staging during publication or removal. Valid intermediate layouts can be resumed. Unknown or incomplete content stops cleanup. |
| Temporary owner files and `/tmp/c5-dts-debug/trace` | A private RAM stage belongs to the active owner. The trace exists only on request and is explicitly cleared at uninstall. |

The manifest is evidence of what the installer created. Cleanup reconstructs the allowed layout from compiled constants, verifies the receipt and checks files before unlinking them. A path inserted in a modified receipt cannot choose a deletion target. This detects accidental modifications and ambiguous ownership. There is no protection against a privileged actor replacing the program itself.

[Homebrew's startup script](https://github.com/webosbrew/webos-homebrew-channel/blob/v0.8.0/services/startup.sh#L127-L132) runs the hook directory during normal startup. The entry checks its location, Homebrew marker, installed pair and activation record. It starts the controller in the background with the standard streams disconnected. The controller and an independent owner apply the [event-based startup policy](LAUNCHER.md#proving-the-request-is-still-current). A clean release can renew a recurring permission. An interrupted claim cannot renew itself. Homebrew can skip hooks during failsafe startup, so a skipped hook cannot be counted on to restore a saved value.

## Local service contract

The [local service](../webos/service/bridge.c) checks the application identity and maps an empty request to one of the [defined operations](../webos/service/operations.h). The app checks the JSON response and refreshes state after changes. Each operation below follows `c5-supervisor --c5-app`. The service does not expose the internal worker or engineering commands.

| Action | Operation | Explanation for the viewer |
| --- | --- | --- |
| Status | `status` | Show whether a previous installation exists, its loading mode, the observed input family when available and whether the driver is present. A loaded driver alone cannot confirm receiver playback. |
| Review changes | `receipt` | Show the original HDMI setting, managed files, activation state and whether the files still match. |
| TV sound checklist | `sound read` | Display the current Sound Out, Digital Sound Output, eARC setting, four HDMI input formats and separately observed return link. |
| Change a preference | `sound` with one [fixed action](src/device/launcher/app/sound.rs) | After explicit confirmation, set one available LG sound preference and verify two matching readings. The app cannot choose arbitrary keys or values. These user choices persist independently of the installation receipt. |
| Check compatibility | `check` | Check eligibility for a fresh installation. Missing observations prevent approval. Deployment also checks the storage layout and release files. |
| Install | `install` | Save the original setting and install the controller and driver in a disabled state. An existing installation returns its status without updating it. |
| Load at power-on | `enable power-on` | Save the DTS profile and load when the audio path is ready. This can shorten silence at the beginning of a movie. |
| Load on first DTS stream | `enable first-stream` | Save the same profile and listen for the first eligible DTS stream. Sound can take a few seconds to start. The driver then stays available for subsequent tracks. |
| Disable | `disable` | Stop new activations, release safely and restore the original setting. Keep the software installed. Complete this step before changing modes. |
| Restore TV and uninstall | `uninstall` | Verify the original setting and remove the startup entry and managed files. The webOS app can then be removed separately. |
| Create support report | `support` | Preview compatibility information locally. Nothing is uploaded. |
| Temporary verbose logging | `verbose on`, `verbose show`, `verbose off`, `verbose clear` | Start a new recording, review events, stop collection without erasing events, or stop and erase the recording. |

The installer requires a trusted, private staged pair. Only the verified installed executable can enable a mode. A successful enable request means startup was requested. Query status again to distinguish waiting, starting and loaded. Both disable and uninstall can return `complete: false` and `retryAfterQuiet: true`. Retain the user's intent and repeat the request until completion or a visible error. `recovery_required`, `restore_pending` and `check_required` must never become a green success indicator.

### First app screen

Overview shows the next available action. It explains the access request before contacting Homebrew Channel. An update may require that permission again. For an existing installation, Manage offers **Restore TV and uninstall** even when fresh setup would fail. The confirmation displays the original HDMI value. An unsupported TV can preview a report without installing audio software.

## Compatibility and support reports

The [device check](src/device/launcher/app/support.rs) requests the model, firmware and SDK versions using LG's [TV Device Information API](https://webostv.developer.lge.com/develop/references/tv-device-information). The initial profile expects `OLED77C5PUA` or its measured full identifier and firmware `33.31.69`. A model label alone cannot authorize setup. The code also checks the exact kernel release `5.4.268-329.ptl4tv.5`, kernel build ID, audio timeout, temporary storage, module policy when available, [eight reference module hashes](src/device/driver.rs), configuration preimages and absence of the custom driver. Load-time checks still apply. The automatic path currently qualifies the measured eARC setup. Separate ARC and Optical playback trials do not establish automatic activation on those routes.

The optional `c5-support-v1` report is generated on demand, including when installation is unavailable. The app shows selected details and encodes the derived fields as compact JSON in a QR code. It writes no export file and uploads nothing.

| Included | Omitted |
| --- | --- |
| Recognized model family, numeric version fields, platform comparisons and build fingerprints | Serial numbers, regional suffix, network identifiers, raw API replies and arbitrary device text |
| Kernel metadata digests, availability of audio interfaces, presence and fingerprints of eight reference modules and six HDMI/audio libraries | Kernel, library and module contents, symbol lists, addresses, paths, firmware extracts and configuration files |
| Sizes, ELF class and machine number where available, event mode, supervisor version and checksum | EDID bytes, media, playback history, receipt contents and raw logs |
| Retained verbose events when readable, with status, fixed names and elapsed milliseconds | System logs, file contents, calendar dates, free-form messages and payloads |

Missing fields are reported as absent or unknown. Fingerprints can identify an already analyzed build and narrow down which components changed. They cannot establish the behavior of unknown code. A later release must qualify a new target separately, checking its audio interfaces, driver compatibility and restoration behavior before offering activation. Further evidence may be necessary.

### Logging and storage

The [diagnostic recorder](src/device/launcher/trace.rs) is off by default. The optional trace records only elapsed time and a fixed list of lifecycle events. It stops adding entries after **15 minutes** or at **16 KiB** and stays available in a private RAM file until cleared, replaced by a new recording, removed or lost on reboot. The first entry that cannot fit stops collection. Earlier rows remain intact. Reports include a snapshot even if collection has stopped. A busy, unreadable or malformed history sets `verboseUnavailable` without including its contents or blocking the rest of the report. A trace write failure cannot authorize loading or prevent driver release. Existing OS and kernel diagnostics are separate. These limits are project choices. LG's [app debugging guide](https://webostv.developer.lge.com/develop/getting-started/app-debugging) describes development tools for web apps and JavaScript services.

Setup, activation, permission transitions and verified restoration require durable writes. Idle polling does not append a flash log. The supervisor uses live decoder state and driver counters while waiting for output, then verifies the matching LG callback. It still uses kernel history to distinguish a current rejection from an older stream and to verify parts of recovery.

## Validation before app integration

| Offline check | Result |
| --- | --- |
| Default Linux build and emulated ARMv7 | 184 and 182 supervisor tests respectively, plus seven example tests on each. Two process tests are native only. |
| Comparison build and lab build | 183 and 184 native supervisor tests, plus seven and nine example tests respectively. Formatting and Clippy with warnings denied passed. |
| Private recorded playback and faults | Native and emulated ARMv7 reproduced the earlier decisions across 19 recordings and 2,249 responses. Both stopped on the offending observation in all 34 fault cases. These recordings exercise the audio decision engine. |
| Filesystem and recovery | Both loading modes used disposable directories, a test activation lease and a simulated configuration service. Package removal, compatible reinstall, a busy owner, failed restoration, another change to the key and successful retry were exercised. Modified files, permissions, receipts, redirections and unknown contents blocked unsafe deletion. |
| Unsupported host | Both release binaries refused setup, direct startup and extra removal arguments. Both produced a bounded support report without device or network identifiers in the inspected fields. |

The ARMv7 supervisor was 1,580,900 bytes with SHA-256 `7909b9a57646e4b1ac4273cbcf2b44ddd38eb5c967f04c50d7d8babbbf3ede90`. The C driver was unchanged. Only source and documentation are distributed here.

## App integration checks

Version 0.1.3 added one regression test for release while this app is in the foreground. Startup requires its original checks. Release requires an existing owner, idle decoders, no HDMI audio clock, a stable foreground and unchanged counters. Three additional tests cover the sound menu, bounded changes and failures. Two tests cover retained events and report inclusion. That build passed 190 native tests and 188 on emulated ARMv7, plus seven example tests on each. The 19 recorded sessions and 34 fault cases retained the prior decisions. Its ARMv7 supervisor SHA-256 is `7aa0f5160ec3d5b49db9da7b12762d329bb8c09a41ac7ebcb1b38d878b9bc0c7`.

## Disabled installation on the C5

Version 0.1.3 ran on the reference TV with firmware 33.31.69. All actions used the control panel. The test independently compared its [installation receipt](src/device/launcher/app/files.rs), on-disk files, controller status and LG settings.

| Check | Observed result |
| --- | --- |
| Cancel setup | The installation directory and startup entry remained absent. |
| Install and choose **Done** | Overview showed **DTS is off**. There was no activation record, selected policy or loaded driver. |
| Open the receipt | The saved value was `TrueHD`. The driver, supervisor and startup executable had the expected hashes, ownership and permissions. |
| Close and reopen the app | The disabled state and receipt survived. Canceling removal kept all files intact. |
| Restore TV and uninstall | The supervisor, module copy, startup entry, receipt and staging files were absent. Overview showed **Ready to install**. The separate control package remained installed. |

The effective setting already matched the saved value. The original LG configuration files, EDID cache and Homebrew startup script kept their hashes and modification times. This exercised the path that skips a configuration write.

## Activation through the app on the C5

The next trial used the same 0.1.3 package on firmware 33.31.69. It exercised **At power on** on a running TV, with a black picture on HDMI 3 and eARC confirmed on HDMI 2. It did not include a reboot. **Both playback checks passed with assistance.** Activation and removal in that version needed a reliable way to refresh the formats that a connected HDMI source can see.

### Startup and playback

1. **Enable DTS** changed both the saved and effective model to `TrueHD+dts`. The TV and source still reported the original HDMI 3 EDID, including TrueHD and neither DTS format. The controller was waiting. The [startup check](src/device/standalone/native.rs) requires both formats on a connected, selected HDMI input.
2. Switching eARC off and back on in Diagnostics refreshed the offer. Both the TV and source reported DTS and DTS-HD. The next check found an armed record without a running supervisor. The cause of the exit is unknown.
3. We disabled and re-enabled through the app with RAM diagnostics on and supplied silent 48 kHz stereo PCM. The supervisor reported a successful audit, load and verification. This sequence does not isolate which steps were necessary.
4. The source sent two separate 23-second silent bitstreams with its audio position advancing. The same driver stayed loaded. We checked the matched decoder, a new accepted output event, LG’s eARC format and an unmuted Pass-Through route for each.

| Source | LG input and accepted event | LG output callback | Continuous stable interval |
| --- | --- | --- | --- |
| DTS core | DTS, decoder codec 48, event 5 | 2-channel carrier at 48 kHz | 43 observations over 13.13 s |
| DTS-HD MA with verified lossless extension | DTS_HD, decoder codec 51, event 7 | 8-channel carrier at 192 kHz | 43 observations over 13.13 s |

Neither stable interval showed a new underflow or a DSP reset. The carrier channel count describes the transport. The TV identified the second stream as DTS-HD. The MA identification comes from the source file. The test did not measure audible quality, receiver decoding or bit-for-bit preservation of the extension.

### Disabling and restoring the HDMI offers

**Disable DTS** blocked new starts. After the player closed, the app kept showing **Waiting for audio to stop**. The TV still reported PCM with a 192 kHz clock. The [release check](src/device/driver/late/local/startup.rs) requires zero audio data and clock values for silent release in the app. It also permits a verified, stable 48 kHz stereo PCM route when an HDMI input is in the foreground. Returning to HDMI 3 and sending silent stereo PCM allowed the supervisor to unload and restore `TrueHD` without forcing removal.

On reopening, **DTS is off** and the original receipt matched. Canceling removal kept it intact. Confirming **Restore TV and uninstall** returned to **Ready to install**. The driver, job, installation directory, staged files and RAM event history were gone. HDMI 1 and 4 matched their original EDIDs. HDMI 2 and 3 still differed. The source on HDMI 3 continued to see both DTS formats.

During a separate refresh, **eARC Support → Off** succeeded. Sound Out changed to TV Speaker and the [settings check](src/device/launcher/app/sound.rs) rejected the request to turn eARC back on when its two menu reads differed. The app showed **Change unconfirmed**. An independent test guard restored the original HDMI output and eARC preference. The app did not perform that last recovery by itself.

**Final verification** matched the two original LG configuration files, EDID cache, startup script, four port EDIDs and all 24 control package files by hash. The original sound preferences, volume and eARC link were back. HDMI 3 advertised TrueHD without either DTS format, as confirmed from the source. Stock stereo PCM reached eARC with the driver absent. No project process remained after the control service idled out.

## HDMI refresh and first-stream recovery in the packaged app

Three separate conditions explain the difference between a saved setting, an advertised format and a working driver.

1. **HDMI capability.** LG can save `TrueHD+dts` while a connected source still reads an older EDID. An explicit enable or restore in the foreground app can now [request an audio-only EDID update](src/device/standalone/refresh.rs) through LG's input manager. The driver must be absent. The controller checks the return port, confirmed eARC capability, bitstream preference, current EDID, speaker map, both LG control records and reversibility. A connected, eligible input with a stale offer can receive one hot-plug pulse. The controller verifies the resulting EDID and takes new observations before any further action. It skips already correct and ineligible inputs. Only a foreground restore in 0.1.17 or later can touch a stale return port. A missing reply never authorizes a second pulse.
2. **First DTS-HD stream.** Opening the app can stop the PCM decoder while the HDMI mode remains PCM. Returning to HDMI can reopen PCM without another mode notification. The [event parser](src/device/driver/late/local/continuity.rs) recognizes the service stop, decoder configuration, PCM selection and successful start, transition out of PCM, matching slot stop and subsequent DTS-HD request. The configuration and start must agree on their worker. Stop may come from another worker of the same service. The two HDMI events must still have the same reader and physical input. This evidence qualifies one specific retained pipeline shape during the hardware audit. It cannot authorize a load by itself. Missing history or an ambiguous graph can still cause a guarded stop.
3. **Driver release.** The [release check](src/device/driver/late/local/startup.rs) recognizes a retained 48 or 192 kHz clock when the foreground app requests retirement of its own loaded driver. It requires the HDMI decoder to be stopped and muted, its peer closed, no encoded output, and an unchanged audio graph, EDID and counters for at least 2.1 seconds. If LG keeps reporting DTS at 48 kHz or DTS-HD at 192 kHz, the supervisor also checks that video InfoFrames continue arriving on that port while audio InfoFrames have stopped. It compares the audio count and link generation across the whole release window and checks again immediately before release. InfoFrames carry metadata. Their absence alone would be insufficient. This exception is unavailable for insertion.

The new path avoids the manual eARC toggle used during the 0.1.3 trial. The [sound checklist](../webos/ui/sound.js) warns that changing eARC can move Sound Out to TV Speaker. A changed menu cancels a stale request. The app can reread the settings and direct the user to Sound Out. It never silently selects another destination. An ambiguous result after a write still calls for **Refresh**.

### Version 0.1.7 hardware checks

On the running reference TV, the test installed the audio software, enabled a loading policy, played two silent HDMI 3 files, then disabled and uninstalled through Manage. A separate measurement checked the live input, decoder slot, driver identity, eARC callbacks and recovery. Each policy started with a fresh installation.

| Selected policy | First file | Second file | Before disabling | Time to verify disabled |
| --- | --- | --- | --- | --- |
| First DTS stream | DTS-HD MA | DTS core | LG still reported DTS at 48 kHz after the source closed. | 13.51 s |
| At power on | DTS core | DTS-HD MA | LG reported PCM with a retained 192 kHz clock. | 13.65 s |

The disable times include navigating the app and independently verifying the files and receipt. They are unrelated to playback latency. In the first-stream run, about 5.9 seconds elapsed between the first measured DTS-HD input and the full set of valid output checks. The TV can briefly report unsupported audio before recovery.

DTS core matched decoder codec 48, event 5 and a two-channel, 48 kHz eARC carrier. DTS-HD MA matched decoder codec 51, event 7 and an eight-channel, 192 kHz carrier. Carrier channel counts describe HDMI transport. Each pair kept one active driver instance. Each of the four files yielded 46 consecutive valid readings over more than 14 seconds with a steady underflow counter, and the DSP reset count remained zero. The absolute underflow counter did rise between checks, especially while the idle input retained the last format. The observation windows do not measure those transitions or audible quality.

The app used the saved `TrueHD` value, verified all four HDMI profiles before removal and preserved the receipt when the first uninstall prompt was canceled. Confirmation then removed the driver files and startup entry. The control IPK remained installed. The package tests used a running TV. Cold start, overnight use and reinstalling an app removed ahead of the audio software are separate tests.

The release build passed 195 native and 193 emulated ARM tests, plus seven example tests on each architecture. Native and ARM decisions matched over 2,249 observations from 19 recordings. Both stopped at the offending observation in all 34 fault cases. The packaged UI passed 268 assertions including stale eARC changes. The eARC preference stayed on during these hardware runs.

The test IPK SHA-256 is `7a41ff084b8ade1bc4abb60e9cdd4cdb2102359e46272fd06d0b3e3a819fd007`. The ARM supervisor SHA-256 is `a02af45045b79d308c37c366ff91da0558cf72d82862de0e4aeef39ad06afbd0`. The unchanged module was reproduced from its release source archive.

### Version 0.1.9 validation

The original HDMI 1 audio block was restored with LG's input service before installing the new IPK. HDMI 2 through 4 already matched the originals. A private replay using the four exact restored captures reproduced the stale HDMI 1 digest, rejected the stale set and rebuilt the original input byte for byte. Synthetic cases cover all return ports, every combination of stale inputs, a previously cleared activation, a failed read and a failed verification. The release tests include the measured stopped PCM graph and changes that must block a quiet release.

The builder passed 206 native and 204 emulated ARMv7 tests plus seven example tests on each architecture. Both builds reproduced the previous 2,249 decisions and 34 fault rejections. The packaged UI passed 296 assertions. LG registered version 0.1.9 on the C5. All 24 package files matched the manifest, all four EDIDs still matched the original captures and the model remained `TrueHD`. The driver, managed launcher and startup entry were absent. A later live trial exposed the additional release case described below.

### Version 0.1.10 manager release

LG keeps separate state for the incoming HDMI signal, decoder slots and outgoing audio. Opening the management app can stop the decoders while the HDMI signal still reports a format. Waiting for the source to stop transmitting then leaves the app stuck. Version 0.1.10 also checks whether the audio path is already detached.

| Observation with the manager open | Required evidence |
| --- | --- |
| Last request alternates between an encoded label and no audio | Match the requested format in the source decoder. The link must still receive audio and video InfoFrames. |
| Previous 48 or 192 kHz PCM clock remains visible when a source closes | Require advancing video, a nonzero but stationary audio InfoFrame count and unchanged clock and format counters. A transition between live and stationary audio restarts the observation. |
| Live 48 kHz stereo PCM after switching inputs | Distinguish the unique stopped PCM slot from a previous input with an empty source. The old slot may retain a stereo PCM request. Its source rate and bitrate must both be zero when its current and source formats are unknown. |
| Switching back with 192 kHz left on the selected input | Check both decoders. A stopped 48 kHz PCM slot can still belong to the previous input. Check that slot's exact PCM telemetry, then require a matching request and a drained source on the selected link. |

These cases require the management app in the foreground, the same existing driver owner and two distinct stopped, muted HDMI slots. The optical path must be closed and the PCM return path must report zero channels and no new underflow. The supervisor checks both decoder rows twice per sample and compares successive samples, driver counters and profiles for at least 2.1 seconds. A running decoder, ambiguous stereo slots, changed driver identity or DSP reset prevents release. The earlier check for the two-channel empty PCM FIFO remains separate. These rules only authorize release. They cannot authorize loading the driver.

During the trials, the controller refused to finish removal when the model setting had returned to `TrueHD` but two inputs still advertised DTS. Returning to the manager allowed it to restore and verify the profiles. The receipt remained available until cleanup succeeded.

#### Validation on the reference C5

The live checks kept the management app in the foreground while sending the same commands to its installed Rust controller over SSH. They included the actual TV driver, status reads, EDID readback and rendering of the HDMI detail panel. They did not automate the remote-control click path or Homebrew consent. The browser suite covers the UI actions separately.

- A fresh input launch observed the panel reading badge data. The C5's expanded panel showed DTS for core and DTS-HD for the Master Audio sample. The PCM control retained the original label. An older panel can still need setup or refresh.
- The recorded and hardware checks distinguish a live silent PCM carrier from a closed source with old clock readings. The first builds encountered both kinds of false wait. PCM is a valid input for safe release only when the relevant path checks also pass.
- Two attempts to enable immediately after installing the managed software returned a launcher state error. The controller restored the original profiles and model. One attempt left a pending receipt until the manager verified restoration. Retrying from the manager succeeded in both cases. The precise cause of the refusal was not isolated.

The builder passed 212 native and 210 emulated ARM tests plus seven example tests on each platform. The packaged UI passed 308 assertions. The C5 ran 37 focused Rust tests in a temporary RAM directory. Test cases for refused actions and corrupted observations only use fixtures.

The SHA-256 of the test IPK is `6a66996014bb5f595cc0504288abfd899f2ed13ea4720894c11bd038c0f99c23`. The installed Rust supervisor is `1575c9ac104139496ee7ece99b4129d74295390212e402c6e4d0e4309c15a625`. The kernel module did not change.

| Policy during the live check | HDMI 3 input sequence | Action while the manager stayed open | Verified result |
| --- | --- | --- | --- |
| First DTS stream | DTS core, then DTS-HD MA, then close the source | Disable while the C5 retained a 192 kHz clock and an older stereo PCM slot | Driver absent and four profiles verified after 11.1 s. A separate uninstall removed the audio files. |
| At power on | PCM, DTS-HD MA, DTS core and PCM | Switch to HDMI 1 with continuous idle 48 kHz PCM, open the manager and request uninstall | Driver, audio files and startup job gone after 11.2 s. The source kept sending PCM. |

Times include polling and profile verification. Neither test switched inputs between the stop request and the verified result. Both restored the original model setting, returned all four HDMI profiles to their starting values, removed the panel overlay and finished with zero DSP resets. The first-stream driver was absent before the first encoded signal. The power-on driver loaded during PCM. These were live policy tests on a running TV, without a power cycle. Both formats used silent samples and the C5 reported eARC passthrough. No receiver listening test was performed.

The installed executable also replayed 19 recordings on the TV. All 2,249 decisions matched the builder output byte for byte. Each of 34 synthetic fault sequences stopped on the expected observation with the expected reason. No faults were introduced into the live audio path.

After these tests LG's package manager removed the control app and service. The app was absent from the registration list and its application, package and service directories were gone. A clean installation of the same IPK matched all 24 manifest hashes. The original model and all four HDMI profiles were intact. The source on HDMI 3 independently read its original EDID. The clean install left the audio software uninstalled, with no managed launcher, loaded driver, startup job or active panel overlay.

## Version 0.1.11 background HDMI panels

**Enable DTS** and a change of startup mode now request one [background refresh](src/device/launcher/app/badge/refresh/background.rs) after successful activation. The service accepts an empty request from the manager. The Rust controller checks the installation, session state, foreground app and mounted panel. The four viewers are prepared in order, including the viewer for the eARC socket. The [manual action](src/device/launcher/app/badge/refresh.rs) in Manage retains its separate confirmation, skips the return socket and can open the chosen input.

### C5 checks

On firmware 33.31.69 the package installer updated the manager and all 24 files matched the IPK. The packaged controller ran the enable and background refresh operations over SSH with the app in front. The button flow was exercised separately against the UI extracted from that IPK with a simulated service. A request while DTS was disabled was rejected.

| Startup setting | New hidden viewers that opened the mounted QML | Time for badge preparation | Foreground observed |
| --- | --- | --- | --- |
| First DTS stream | HDMI 1, 2, 3 and 4 | 7.36 s | DTS Passthrough |
| At power on | HDMI 1, 2, 3 and 4 | 7.14 s | DTS Passthrough |

Both runs returned all four IDs. Each viewer had a new process with the matching HDMI app identity and partial preload mode. The live TV process retained its identity. The same preload marker was restored, eARC remained connected and the DSP reset count stayed at zero. Between modes, disable restored TrueHD and all four starting EDIDs. After the second run the selected policy was power-on and the supervisor was waiting for HDMI audio.

These checks cover preparation while the manager is in front. They do not verify the pixels of a subsequently opened banner, uninterrupted playback, or cache retention after a restart. No HDMI input was selected for this test. Enabling the audio feature can still renegotiate an existing source. The previous version's release check also waited while webOS reported Screen Saver. Waking the same app allowed normal retirement.

After the package update, Homebrew access and the saved mode were verified. A generic failure dialog cleared after refreshing status. In an offline reproduction a busy status read immediately after an access grant produced that same dialog even when the next read succeeded. The precise error from the TV was unavailable.

The builder passed 217 native and 215 emulated ARM unit tests, plus seven example tests on each architecture. The packaged UI passed 338 assertions. The C5 ran 42 focused tests, reproduced 2,249 decisions across 19 recordings and matched 34 simulated fault rejections.

## Version 0.1.15 background HDMI release

On firmware 33.31.69 the HDMI receiver, the audio decoder and the eARC transmitter can disagree during an app switch. A source can continue supplying DTS-HD after webOS stops consuming the stream. The last requested codec can also outlive the movie.

A temporary diagnostic build recorded the decisions in RAM. Read-only observations captured the foreground app, input clocks, both decoder slots, output format, underflow count, HDMI events, driver counters, owner lifetime, saved setting and EDID fingerprints. Two sequences reproduced the old wait. In both, LG left one slot open with `Start=0`, `Mute=0`, `UserCodec=DTS_HD`, both current and source codecs unknown and no source rate or bitrate. The other slot was closed.

* Switching directly from a playing movie left a 192 kHz HDMI stream. In one capture the empty Pass Through output kept counting underflows. Even after stopping playback, the source alternated between `NO_AUDIO` and `DEFAULT` with the previous clock.
* Stopping the movie first left a zero-channel PCM output with a stable counter. The stale codec request survived the switch to the manager.

The previous release rules required different evidence of quiescence, including a muted slot for this topology. Advising the user to stop the movie could leave the request pending indefinitely.

### What changes during Disable

1. The [owner loop](src/device/launcher.rs) first tries normal release. Only an explicit disable or removal request can ask webOS to close a cached viewer. Ordinary runtime, standby and a stop without disable cannot take this branch.
2. The [viewer check](src/device/driver/late/local/startup/viewer.rs) requires the manager in front, the TV awake, the same owner, a zero-channel eARC path, inactive optical output and two stopped decoder slots. One slot must be closed. The other must still identify a specific HDMI socket. The code cross-checks the full decoder rows and validates the same unique viewer process and unchanged driver counters before requesting closure by app ID. It never selects an input or sends a playback command to the source.
3. A successful close only permits the owner to keep waiting. On a later poll the [release checks](src/device/driver/late/local/startup.rs) must independently prove a stable quiet path. The fully disconnected case requires all HDMI clocks cleared, two closed slots with cleared requests, an empty PCM return and a stable underflow counter. The existing 2.1-second observation and final recheck still apply. There is no forced unload.
4. The manager polls for completion, restores the saved model value and verifies all four HDMI profiles. The screen distinguishes a pending decoder release from restoration after the driver is already off. The normal package omits the temporary decision recorder and keeps verbose logging opt-in.

### On-device results

The TV installed the standard IPK from Homebrew Channel. All 24 installed files matched the package. A paired remote selected the permission, installation, startup, enable and restore controls in the real UI. A separate read-only observer sampled the TV about every 215 ms. Each row below required a confirmed 192 kHz DTS-HD input, accepted driver events, a running decoder and eARC Pass Through before the app switch.

| Mode selected on the running TV | HDMI 1 playback when opening the app | Control | Both slots closed | Driver gone | Restore complete |
| --- | --- | --- | ---: | ---: | ---: |
| At power on | Playing DTS-HD MA | Overview | 1.3 s | 5.0 s | 11.0 s |
| At power on | Stopped at movie details | Overview | 0.9 s | 4.7 s | 10.8 s |
| First DTS stream | Playing DTS-HD MA | Overview | 0.6 s | 4.3 s | 11.0 s |
| First DTS stream | Stopped at movie details | Manage | 0.9 s | 4.5 s | 11.6 s |

Times start at the first observation of the saved disable request. Completion means the driver was absent, the model was back at `TrueHD`, all four input fingerprints matched their baselines and only the installed payload and receipt remained. The UI may take another poll to update. The manager stayed in front. No input round trip was needed. In the two playing cases the source remained in playback through restoration. During all four normal-build disable requests the stopped decoder retained the DTS-HD request and the output already showed zero-channel PCM. The earlier empty Pass Through variant was covered by a regression fixture. Its full transition after closing the viewer remains unverified on hardware.

One additional First DTS stream attempt saw the HDMI signal and consumed the startup permission without establishing a resident driver. The app showed **Recovery required**. **Restore setting** restored all four inputs, and the repeat is the final row above. The available observations do not identify the failed startup check. This attempt is excluded from release timing. No cold boot, standby or other firmware was tested in this series.

An isolated replay paired the 127 rejected manager decisions with the nearest full decoder observations from the same driver instance (maximum separation 193 ms). The new selection check identified the expected HDMI 1 viewer in all 85 empty Pass Through samples and all 42 empty PCM samples. It refused all 381 variants with a running decoder, HDMI in front or a different owner. These checks exercise viewer selection only. They cannot establish whether webOS will close a viewer or whether the subsequent hardware release checks will pass.

Build checks passed on the builder with 224 native and 222 emulated ARM unit tests, seven example tests per target, Clippy with warnings denied and 375 assertions against the UI extracted from the standard IPK.

## Version 0.1.17 development build

### Reproducing the stale eARC profile

After a new boot on the reference C5, the saved and effective model was `TrueHD`. HDMI 1 and HDMI 2 still advertised DTS core and DTS-HD, with no audio driver running. In 0.1.16, Restore repaired HDMI 1 and correctly withheld success because HDMI 2 was still stale. Its update loop excluded the active return port even though verification included it.

A separate, controlled update through LG's input manager restored the expected full HDMI 2 image at the first read, 0.23 seconds after the request. Its original Dolby descriptor ended in `670400`, different from the `675400` variant on another input. LG dropped the ARC route and selected TV Speaker. The hardware reported eARC again by 1.23 seconds, but return audio was still inactive after 15 seconds. Selecting HDMI (ARC) Device in the app's sound checklist restored active eARC. This was a manual recovery on 0.1.16.

### Foreground restore

1. Check the installed receipt, absent driver, original effective and saved model, app in front, cable, bitstream selection, verified eARC route, receiver capabilities and both LG control records. Preserve unrelated EDID data. Check that reversing the proposed edit reproduces the entire current image.
2. Handle eligible stale source ports first. Check all other hardware images before updating the return port. Write a small recovery record under the activation lock before issuing its single hot-plug reset.
3. Observe LG's output selection and link. Allow natural recovery. If LG settles on TV Speaker with the eARC hardware available, request only the previous HDMI output through the checklist's verified setter. Recheck the selection and hardware before writing. Never select HDMI over Bluetooth or Optical. A missing reply does not trigger a second write during that attempt.
4. Require the expected full return image, all four original offers without DTS, the active eARC route, the same receiver capability digest and the transmitter's On state. A settings toggle or a cable indication alone is insufficient. A failed check leaves the request pending. A retry rechecks the route and all inputs, including sources that LG may have republished while reconnecting.

### Why an automatic start can be skipped

The recurring owner spends its launch permission before loading. In this incident the previous `spent` record survived a fresh boot. There was no `armed` record, live owner or loaded driver. The boot job was present and the factory model returned to its original value shortly after startup. The recorded HDMI CEC wake reason identifies what woke the TV. It gives no evidence about how the prior session ended.

[Automatic retirement](src/device/driver/late/local/startup/shutdown.rs) requires completed Active Standby, a stopped and muted HDMI decoder, quiet outputs and matching observations for 2.1 seconds. A gap over two seconds restarts the observation window. The comparison includes HDMI N and CTS, output counters and the driver state. Final verification, clean removal, healthy LG audio services and the controller acknowledgement all precede renewal. A full shutdown can end either process before those checks complete. Offline tests also reproduced a missed renewal window by varying CTS by one count despite quiet decoders. No prior-boot log identifies the failed step on this TV.

Verbose mode now distinguishes the power transition, busy audio, missing samples, a changing HDMI clock or other readings, sampling gaps, quiet hardware, driver retirement, acknowledgement and renewal. It remains optional and RAM-only. Capture these events externally during a controlled shutdown because a full reboot clears them. The crash safeguard remains in place.

### Offline validation

The builder passed 230 native and 228 emulated ARM unit tests, seven example tests per target, the boot-lab variant, formatting and Clippy. The 24-file package passed the native service checks and 429 UI assertions. In a separate test copy, simulated device replies exercised every subset of the four stale ports with both automatic and speaker-fallback recovery. Two retries covered a failed output change and a newly stale source. The 127 saved viewer-release observations and their 381 refusal variants also passed.

### App restore and power cycles on the C5

On firmware 33.31.69, the test used the remote to grant access, install the audio software and operate the app. A separate observer recorded the physical EDIDs, sound settings, transmitter, driver and launch state. Both fresh boots produced the same stale HDMI 2 offer during restoration as the original incident. The tests used PCM or silence. They verified the TV output without an audible check at the receiver.

| Observed during Disable | After visiting two inputs | HDMI 1 only |
| --- | --- | --- |
| Driver release | Needed a return to idle HDMI 3, then reopening the app | Automatic in about 3.5 s |
| Four physical EDIDs and saved model | Matched the original images and `TrueHD` | Matched the original images and `TrueHD` |
| TV Speaker to HDMI Sound Out | Automatic in 2.7 s | Automatic in 2.7 s |
| TV Speaker to active eARC and transmitter On | 8.2 s | 8.0 s |
| App cleared recovery state | 1.5 s after active eARC | 1.5 s after active eARC |

The app updated HDMI 2 last. The eARC cable became visible before the transmitter started. The app waited for the live route and left eARC Support on. In the single-input run, Disable took about 21.5 seconds from recording the stop request to clearing recovery. No additional button presses or input changes were needed. Neither run reported a DSP reset.

**Shutdown and wake.** Quick Start+ was off. With the source awake in one run and asleep in the other, the TV entered Active Standby via the TV remote. In the second run a CEC Standby request alone left the TV active. The supervisor trace showed quiet sampling, verified retirement, release and acknowledgement. Renewal followed the first standby audio event by 5.59 and 5.50 seconds respectively. The C5 recorded `hdmiCec` and a fresh boot on both wakes. The supervisor started on both boots and the driver loaded on eligible audio. A running owner with `spent` is expected. The earlier case of `spent` surviving without an owner did not recur. The original shutdown has no surviving trace to explain the missed renewal.

**Two outstanding cases**

* After visiting HDMI 1 and HDMI 3, LG kept two stopped and muted decoders bound. The peer had zero channels and an unknown decoder format but still requested PCM. All 366 pending app samples showed this pair. An isolated replay reproduced the refusal. Changing only the peer's requested codec to `UNKNOWN` in the replay allowed the check to pass. This does not establish that releasing a real driver in that state is safe. The app resumed the pending restore after a return to idle HDMI 3, without a forced unload.
* On the first enable after the eARC repair, HDMI 1 advertised both DTS formats in the app. In the single-input capture, its hardware image reverted to stock on the first sample with the HDMI viewer in front. The supervisor remained `armed` with 48 kHz PCM and no driver. Repeating Disable and Enable through the app kept the DTS offer across viewer startup. The driver then loaded about 4.2 seconds after the first HDMI 1 observation. A successful in-app readback alone cannot guarantee the next viewer will keep that offer.

## Version 0.1.18 source profiles

### What changed

The C5 can replace a source's EDID after Enable succeeds. On 0.1.17, the TV and a Linux source on HDMI 3 both reported the stock profile without DTS while DTS was enabled. A saved `TrueHD+dts` value or an earlier successful refresh cannot establish what the source sees now.

The [recurring owner](src/device/launcher.rs) now [checks connected HDMI inputs](src/device/standalone/refresh/watch.rs) while waiting for a driver claim and while the verified driver is loaded. Both startup modes share this check. It uses the existing supervisor and LG publication interface. The kernel module is unchanged.

* A link change, physical profile change, foreground change or change in driver ownership triggers a review. A periodic review also catches changes that affect only menu or receiver state.
* The supervisor uses each input's own physical address, video data, non-DTS audio descriptors and speaker allocation. It checks the live image against the predicted reversible edit. A stale service cache is acceptable only for recognized variants of that port's table.
* A confirmed capable eARC receiver can expose both formats on Bitstream inputs. PCM inputs should have neither. After driver verification, the supported ARC and Optical profiles can advertise core only. The installed startup path still requires a verified eARC route. TV Speaker, unstable transitions and unsupported tables suspend repair and may leave the previous offer visible.
* Two matching reviews and a final check of power, route, settings, viewer, hardware, ownership and launch permission precede a request. Automatic writes skip the return socket and disconnected inputs. On the selected input, a live encoded stream or multichannel PCM defers the change. Stereo PCM may be carrying sound even when the source appears idle.
* A request resets the hot-plug signal on one input. Subsequent physical readback must match the predicted image for verification. A missing reply does not authorize a repeat. The history limits requests to two per port in a rolling minute and allows one later regression after a sustained good readback within the same viewing session. Explicit app restoration retains its separate return-port recovery path.

### Validation

The native Rust suite passed 238 unit tests and seven example tests. ARM emulation passed 236 unit tests and seven example tests. The boot lab passed 238 unit tests and ten example tests. Formatting, Clippy and 429 packaged interface assertions passed. A separate replay of captured HDMI 1 and HDMI 3 profiles reproduced the expected image for both startup stages with either a current or stale service cache and restored the original bytes for PCM. The [committed tests](src/device/standalone/refresh/watch/tests.rs) include malformed data, rate limits, a lost reply, cable bounce and protected playback.

The live test used the reference C5 on firmware 33.31.69. The previous audio installation was removed through the manager and all four stock profiles were verified. All 24 installed package files matched the new IPK. The paired remote was used to grant access, install the audio software and enable **At power on** on a running TV. The TV's HDMI 3 image and the source's 512-byte DRM EDID matched, including four valid block checksums and physical address `3.0.0.0`. The source reported the formats in its HDMI audio capability list (ELD) without an EDID override or a forced connector refresh.

| App operation | HDMI 3 result | Independent check |
| --- | --- | --- |
| Enable with eARC, Pass Through and Bitstream | DTS `3d1ec0` and DTS-HD `5f7e07` | ELD coding types 7 and 11 alongside LPCM, AC-3, E-AC-3 and MLP |
| Set HDMI 3 to PCM, then Bitstream | Both DTS formats disappeared and returned | HDMI 1 retained its original DTS offer |
| Change Sound Out to Optical | DTS core `3d04c0` only | Source EDID and ELD lost DTS-HD |
| Return to HDMI (ARC) Device with eARC active | Both formats returned automatically | Source and TV again agreed on the entire image |
| Switch HDMI 3 → HDMI 1 → HDMI 3 | Both offers stayed intact | The same driver remained loaded |

On the Optical transition the C5 initially kept both HD profiles. The first observed corrections were about 5.9 seconds for HDMI 1 and 8.7 seconds for HDMI 3 after the setting changed. On return they were 3.4 and 5.5 seconds after the eARC route was confirmed. These are sample observations. The event history recorded four requests and four matching readbacks. The return port and the unconnected input kept their images during these repairs.

Silent DTS core at 48 kHz and DTS-HD MA at 192 kHz both reached the eARC passthrough path without a DSP reset. This checks the TV path, without a receiver listening test. Disabling eARC on this connection selected TV Speaker, so direct ARC was covered offline only. HDMI Sound Out, eARC, Pass Through and Bitstream were restored. Verbose logging was turned off and the temporary history was cleared.

The viewer-overwrite case was reproduced in replay. The live input switch kept its profiles intact. This run did not exercise a cold boot or the separate two-decoder disable case described above.

### Subsequent 0.1.18 power checks

With Quick Start+ off and **At power on** selected, the source continued to report both DTS formats throughout a short standby and wake. During a separate cold start, uptime reset and the supervisor processes were new. The first complete EDID seen after the disconnect contained both DTS formats. The audio endpoint listed both about 0.76 seconds later. These are source observations from two runs. They do not establish audible start time or explain a later shutdown without a running supervisor.

## Version 0.1.19 restoring unpowered inputs

### Failure observed on 0.1.18

The app reported an incomplete HDMI restore after the driver had stopped and both the saved and effective model values were back to `TrueHD`. The physical EDID on an input can survive a change to the model value. Reading the model or checking for a loaded driver alone cannot verify rollback.

| Input in this incident | Source 5 V | Physical profile before cleanup | Verified recovery |
| --- | --- | --- | --- |
| HDMI 1 | Low | DTS and DTS-HD | Restored this input’s original audio block |
| HDMI 2 | High | DTS and DTS-HD on the eARC return port | Restored last through the existing manager, eARC connected |
| HDMI 3 | Low | DTS and DTS-HD | Restored this input’s original audio block |
| HDMI 4 | High | Already clean | No write, identical full image and 144 Hz mode still enabled |

Version 0.1.18 skipped inputs with no 5 V signal while planning writes. Before repairing the return port, it also required all other inputs to be clean. Retrying in that state could never get past the two stale inputs. A low signal alone does not distinguish a disconnected cable from a source that is switched off.

On the C5, two individually checked requests to LG's input manager restored HDMI 1 and 3. The 0.1.18 manager could then finish the return-port step and remove the installed audio software. All four port images, the original saved configuration, the driver, startup entry and package removal were checked separately. **This was manual recovery on 0.1.18.** The 0.1.19 package was tested offline.

### Scope of the repair

* Only an explicit restore in the foreground manager may repair a low source. Enabling and ongoing reconciliation continue to skip it. An unpowered return port cannot authorize a write.
* The new case requires a verified eARC receiver, Pass Through, Bitstream, matching dynamic control records and a reversible edit on the port’s own EDID. Unknown tables, wrong physical addresses and corrupt checksums still block the repair. A source carrying a previously recognized core-only or limited-rate offer can also be restored on this qualified route.
* Two stable observations include the source level. Before sending, the manager checks the model, ownership, driver absence, power, input and return cable levels, and the complete preimage. A change during the operation stops further writes. Each successful repair must match its predicted digest. LG's service caches can lag behind the hardware.
* The manager checks the other inputs before touching the eARC port. Its separate return recovery record and final verification of all four physical images remain mandatory. No HDMI 4 video capabilities are copied to or from any other socket.

### Offline checks

The [restore tests](src/device/standalone/refresh/tests.rs) cover 512 combinations of four possible return ports, eight source power patterns and sixteen stale profile patterns. They also reject a missing return link, a source appearing or disappearing between planning and publication, corrupt images and unrecognized caches. [Additional tests](src/device/standalone/refresh/watch/tests.rs) distinguish foreground withdrawal from background reconciliation.

A private replay reconstructed the stale HDMI 1 and HDMI 3 images from the saved originals and matched the digests observed during the failure. The 0.1.18 planner skipped both. Version 0.1.19 predicted both original images exactly. No hardware captures are part of the regression fixtures.

The native suite passed 241 unit tests and seven example tests. ARM emulation passed 239 unit tests and seven example tests. The boot lab passed 241 unit tests and ten example tests. Formatting, Clippy, the native bridge checks and 434 packaged UI assertions passed. The driver binary is unchanged from 0.1.18. A live app-initiated recovery with the new controller remains untested.

## Version 0.1.20 standby and remote diagnostics

**Development build.** The enhanced diagnostics package reuses the existing kernel module. All 24 IPK payloads matched after installation on the reference C5. The live standby and wake checks are still pending.

### Decision and timing

1. The [controller](src/device/launcher/power.rs) requests power events from LG's existing power endpoint through one direct Luna client with a private terminal. It bounds line length and reads at most one buffer per heartbeat. A valid hint can shorten the wait for the next owner tick. A silent, unavailable or disconnected client leaves polling available.
2. The [independent owner](src/device/launcher.rs) reads current power and hardware state. When it reports a transition or pending standby sample, the controller changes the wait between observations from one second to 250 ms for up to ten seconds. After that it resumes normal polling and continues checking. No time limit grants or revokes startup permission. These are wait intervals, so the time each check takes is additional.
3. The [standby monitor](src/device/driver/late/local/startup/shutdown.rs) still requires completed Active Standby, the expected driver owner, stopped and muted bound slots or a fully closed peer, and the original output checks. The quiet observation window is still 2.1 seconds. A gap over two seconds, a failed read, a wake or a real state change invalidates the evidence.
4. A different input EDID digest alone no longer cancels quiet evidence. The monitor still reads the EDID. It allows one count of HDMI CTS variation from the first sample when the link and audio data are present and the sample rate, N and CTS are positive. The anchor stays fixed, so cumulative drift starts a new window. Connection, data, codec, sample rate and N must agree. All decoder and output fields, underflows and driver counters remain checked. Even unmatched callback counts can indicate a hook is executing.
5. Release still requires fresh owner and audio health checks, a final quiet observation, verified driver removal and a live acknowledgement. Only the existing recurring permission transition may restore `armed`. A disable request, lost controller, failed health check, failed removal or interrupted acknowledgement cannot be overridden by timing, notifications or diagnostic records. A leftover `spent` permission still blocks the next automatic load.

### Remote evidence

The [optional syslog sender](src/device/launcher/syslog.rs) uses RFC 5424 messages, local0, informational or warning severity. See [administrator configuration](../webos/README.md#optional-remote-syslog). The sender accepts only numeric private or loopback IPv4 with a nonzero port. It sends one small UDP datagram per event, without DNS, a session, retransmission, an acknowledgement or disk buffering. Configuration errors and socket errors are isolated from launcher decisions. The application service still accepts only its fixed operations with empty request objects. The new destination is set through the installed controller only.

| Event | Meaning |
| --- | --- |
| `power_hint`, `power_fallback` | An early power check was requested, or the client could not start or stopped. A silent client can fall back to the ordinary tick without an error event. |
| `standby_power`, `standby_audio`, `standby_read` | Transition unfinished, audio still busy, or a required read unavailable |
| `standby_clock`, `standby_changed`, `standby_gap` | Clock comparison failed, other state changed, or sampling continuity was lost |
| `standby_ready`, `retired`, `standby_released` | Quiet evidence collected, removal verified, acknowledgement requested |
| `standby_ack`, `standby` | Acknowledgement received, then permission renewal completed |
| `health_failed`, `release_failed`, `ack_failed`, `rearm_failed` | A corresponding supervisor check failed |
| `owner_failed`, `refused` | The owner loop or application worker returned an error |
| `boot_unconfirmed` | An active request had an unrenewed spent permission on startup. It does not identify why the previous run ended. |

#### Detailed diagnostics

The enhanced 0.1.20 sender uses the same input for events and state changes. The RFC 5424 application name is `c5-dts`. The message ID names the event. After `uptime_ms`, detail records include a version, a per-process detail sequence and space-separated key/value fields. The original short milestones still work with the same listener. Parsers should preserve empty RFC 5424 hostname and timestamp fields as NILVALUE. Keep the raw packet on the collector for comparison if it treats the PID as the sender.

| Detail | How to read it |
| --- | --- |
| `forwarding`, `manager`, `manager_failed` | Destination set, management action and resulting phase, policy, elapsed milliseconds or static reason |
| `listener`, `listener_wait`, `candidate`, `activation` | Loading mode, checks holding up a candidate, rejection age and time from controller ticket to verification. This timing excludes receiver lock. |
| `hdmi` | Connected flag, audio present, codec, sample rate, HDMI N and CTS |
| `audio` | Slots 0 and 1 list connection, start, mute, current codec, source channels and open state. ARC lists open, connected, mute, output codec, type and channels. eARC lists on/off, type and channels. Optical lists open, connected, light, mute, output codec, type, channels and rate. See also underflows, optical mode and mix. |
| `passthrough`, `passthrough_wait` | HDMI port, codec, eARC codec type and channel count, ARC underflows or an unconfirmed badge observation. This cannot establish audible sound. |
| `profiles`, `route`, `profile_*` | Foreground category, four cable levels and 12-character EDID hash prefixes, route, return port, receiver support and repair decisions. A request alone does not establish success. |
| `driver_stats`, `owner`, `supervision` | Numeric hook counters, self-test and registration status, disable veto, release and owner phase |
| `power`, `standby_restart`, `quiet_proof` | Power state, elapsed quiet time, sample gap, fields that changed, CTS comparison and completion of the quiet interval |
| `*_failed`, `*_wait` | Static reason from the corresponding guard or observer. A wait can be normal while a source negotiates. |

Readings reuse existing observations and never select a route or authorize a load. The sender filters detail fields and bounds the payload. Each thread suppresses detail bursts within 100 ms for the same topic and repeats identical detail only on an observation at least 30 seconds later. Short milestones are independent of that filter. Detail sequences cover generated detail packets only. There is no replay queue. The receiver should index only known keys from recognized packets. Syslog forwarding is independent of the optional on-TV RAM trace.

Packets can be lost or reordered. Use the sender uptime and process ID alongside collector timestamps. A power cut or abrupt process exit can preclude the final message. There is no persistent on-TV event history. The existing opt-in RAM capture now exports the full set of typed profile and standby events through the QR report.

### Offline validation

* The detailed diagnostics build passed 252 native unit tests and seven example tests. ARM emulation passed 249 unit tests and seven example tests. The boot lab passed 252 unit tests and ten example tests. Formatting, Clippy, the native bridge and the ARM pair checks passed. The UI files were identical to the earlier package that passed 448 UI assertions, including QR round trips with the new event names.
* Before the detailed fields were added, native and ARM release builds produced identical decisions for 2,249 observations from 19 ARC and eARC recordings. Each stopped on the intended observation in 34 injected faults.
* Four earlier standby captures supplied HDMI data, decoder rows, output flags and underflows. Unrecorded fields used quiet fixtures. These projections met the quiet requirement 2.24 to 2.33 seconds after the first quiet sample. Injected unmute and changing counters blocked all four. A change from zero CTS to one was rejected. This replay cannot establish actual wake time or speedup on a C5.
* A simulated client tested terminal delivery and disconnect. The loopback collector went offline and returned without receiving a backlog. The launcher simulator exercised both startup modes and both DTS formats with an absent UDP listener and injected send failures. Clean cycles rearmed, playback survived logging failures, and failed release, health or acknowledgement tests denied three subsequent starts each. An invalid or linked configuration could not alter the permission. No external syslog destination was configured.
* Live checks remain for the firmware's subscription responses, standby scheduling, the real network path during shutdown and both wake modes. The earlier unexplained shutdowns cannot be attributed to a specific cause from these tests.

## Version 0.1.21 recovery and field tests

### Loading after a rejected stream

On 0.1.20, DTS-HD MA could fail as the first track and work after DTS core. The failed case reached the listener and the kernel diagnostic. The old test also required a particular combination of earlier PCM, an encoder allocation and a pipeline flag. That combination can vary while the hardware is idle.

The [renderer audit](src/device/driver/idle.rs) now checks both decoder states, ownership of the selected renderer, its peer, the output path, the return clock and active PCM bypass. Encoder allocation alone gives no evidence of activity. A nonzero encoder pointer must be distinct from the renderer, mixer and output. The earlier PCM state and pipeline bit are recorded in `renderer_audit`. The audit still requires a verified rejected DTS request and known firmware structures. A malformed, aliased, active or changing path must fail. This change grants no permission to load on a different firmware.

### A stopped input left open

The TV can keep one decoder open with a DTS request and its mute flag clear after the source stops. A second input may have a stopped, muted PCM decoder. On the reference C5 this survived a change of input and a short standby.

* On a disable or mode change, the app can ask webOS to close the uniquely identified inactive viewer. The [viewer check](src/device/driver/late/local/startup/viewer.rs) rechecks both slots. Closing the viewer does not grant permission to unload.
* During completed Active Standby the [shutdown monitor](src/device/driver/late/local/startup/shutdown.rs) can accept one cached request after rereading the decoder rows. It requires stopped decoding, no active source format or rate on the cached slot, a closed or distinct stopped and muted peer, an inactive optical path and a muted return output with no channels. Any change in the observed requests invalidates the sample.
* The power notification prompts an observation. The existing minimum of 2.1 seconds of consistent observations still gates release. Two seconds between readings is the maximum gap. A one-count variation around the original valid CTS baseline is allowed. Accumulating changes cannot move that baseline. These checks can still miss a short shutdown. A single "stopped" reading is insufficient evidence of settled hardware.
* The final sample, verified driver removal, peer acknowledgement and enabled receipt are separate prerequisites for renewing automatic startup. The boot failsafe is unchanged. Replacing the minimum interval would require evidence that the last in-flight audio operation has finished. The post-release acknowledgement alone arrives too late to establish that fact before removal.

### HDMI restoration

The [foreground restore](src/device/standalone/refresh.rs) re-reads the actual HDMI profiles after LG refreshes its model. A transient read error or an empty plan with a stale profile triggers another check within the bounded planning window. Repeating a source refresh requires a verified earlier write and the same original bytes and route. A missing reply alone cannot justify another write. The return port has its own recovery receipt and runs last. Completion still requires all four inputs to verify.

Remote diagnostics include `renderer_audit`, `standby_cached`, `viewer_close`, `restore_wait`, `restore_port`, `profile_request` and `profile_readback`. A pending profile can surface as `owner_detail_failed`, `worker_failed` and `refused` while the foreground app still owns the remaining repair. Look for the final manager phase and independently read the model and input profiles. A warning by itself does not establish a crash or a completed restore.

### Reference C5 on 33.31.69

The automated tests used the webOS app and a paired remote. They used silent HDMI fixtures and the C5's decoder and eARC transmitter status. Times are from the controller's activation records. They exclude external receiver lock and are not end-to-end listening measurements.

| Scenario | Result |
| --- | --- |
| Fresh First DTS stream with DTS-HD MA | Passed in 6.968 s. The diagnostic saw the encoder allocated, pipeline set and no earlier PCM stop. |
| First DTS stream after short standby | The listener returned on PCM with the driver unloaded. DTS-HD MA passed in 6.954 s as the first encoded track, followed by DTS core. |
| Standby with a stale DTS request on a second input | The supervisor waited for output mute, logged a cached slot, verified 2.266 s of quiet hardware and rearmed. After wake a new core stream started the driver. |
| Mode change with two stopped viewers | webOS closed the retained viewer. The app restored the profiles and enabled At power on without manual intervention. |
| At power on after short standby | The controller returned on wake. A fresh PCM stream established a usable audio path. Activation took 3.057 s, followed by successful DTS-HD MA and core passthrough. |
| Disable from the app | The app completed the pending HDMI repair. The driver was absent, the model was `TrueHD` and all four profiles matched the stock baseline with valid checksums. |

These were three short standby cycles under the same kernel. The DSP reset count stayed at zero. Cold boot, a shutdown that ends before the quiet interval, and overnight standby remain separate cases. The kernel module was unchanged. The test run passed 262 native tests, 259 ARM emulator tests, 264 boot-lab tests and 448 packaged UI assertions.

## 0.1.22 standby release and wake

LG power notifications prompt a fresh read. The controller still polls if a notification is missing. Timeouts bound stalled communication. There is no minimum number of quiet ticks or elapsed time required for standby release.

1. The driver owner waits for completed Active Standby, stopped decoders and safe output mute states. It checks the owner ID, live module state and zero references, and compares callback counters across the audio reads.
2. The controller independently reads the hardware on `standby-check`. A busy response, read failure or changed state prevents release. The owner checks the hardware again after the reply, including output underflows and callback counters.
3. The owner consumes the successful comparison once and rechecks both the power state and hardware before normal driver release. A wake or conflicting observation invalidates that comparison.
4. The controller checks that the module is absent and its owner has cleared before sending `ack-standby`. The independent boot failsafe still requires a successful handoff to renew startup permission. A lost acknowledgement cannot grant permission.

The 2.1 s observation for a manual disable while the TV is awake is separate and remains in `quiet_release`. Logging the duration of the standby exchange has no bearing on whether it succeeds.

After wake the C5 can report a previous DTS label with stalled HDMI packet counters. Before spending startup permission, either policy can discard the candidate and return to listening. Device preconditions remain mandatory. Once permission has been spent, failed validation still blocks loading.

### Local verification on 24 December 2026

Both policies passed a short Active Standby cycle with HDMI 3 sending an encoded stream during power-off. Playback stopped in standby. After wake both policies passed DTS-HD MA and DTS core over eARC and returned to PCM. The source independently read both DTS descriptors. The DSP reset count stayed at zero.

| Mode and audio at standby | Hardware check | Completed standby status to rearm |
| --- | ---: | ---: |
| First DTS stream, DTS core | 100 ms | 1.999 s |
| At power on, DTS-HD MA | 95 ms | 1.912 s |
| At power on, PCM during final shutdown | 100 ms | 1.964 s |

The previous build took 4.043–4.124 s from the same standby status to rearm. These measurements include waiting for LG to mute the outputs and release the hardware. They describe short standby on one TV. They do not establish a cold boot guarantee or audible acquisition time.
