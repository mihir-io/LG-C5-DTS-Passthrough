# Standalone EDID management on the C5

On firmware 33.31.69, LG's own generator can supply the DTS core and DTS-HD descriptors for the measured eARC setup. The [native playback trial](src/device/standalone/native.rs) checks the actual EDID on each socket and accepts a matching profile without writing it again. This avoids manual per-input publication and service restarts. The earlier experiment with LG's external input manager (EIM) is still available separately.

## Recovering a stream already in progress

The [resident follow-up](ENDURANCE.md) integrated the one-time retry with the running supervisor. The same module then handled a later DTS-HD MA stream through LG's normal route. Each format ran for 20 minutes without an underflow increase during playback.

The [late-loading worker](DECODER-RETRY.md#standalone-recovery-on-a-running-tv) handles a different point in playback. The source has already read a DTS-capable offer and LG has already rejected a decoder request. The worker checks the installed profile and retries the audio path using TV-local evidence. It makes no EDID or model writes. The temporary experiment around it publishes a known offer on one socket so the source can start with the driver absent.

Saving `TrueHD+dts` while the feature is enabled could let LG offer DTS before the worker runs. The model value alone cannot establish the first EDID a source actually reads. It also cannot force a player to replace an existing PCM track. Cold power-on, resume, disabling the feature and handling an unavailable driver remain separate validation steps.

## What runs on the TV

The [Rust observer](src/device/standalone.rs) reads LG's foreground, digital sound output, per-input audio choices, HDMI 5 V lines, receiver capabilities, HDMI service records and driver EDIDs. It derives the return port at runtime. Its observation of a live HDMI transport requires an input clock and the matching audio output. It cannot confirm that an external receiver decoded a stream.

| Mode | Scope |
| --- | --- |
| `--c5-watch` | Read-only observation until stopped. No stdin, workstation heartbeat, global deadline, input selection, settings changes or module load. Reports a change, then reports when it settles. |
| `--c5-survey` | Five samples from the same observer. Requires stability at the end. |
| `--c5-edid-replay` | Offline calculations only. Reads a bounded JSON array of captures with a socket number, hex data and an HD choice. It performs no hardware operations. |
| `--c5-generate-replay` | [Offline first-offer planning](GENERATION.md) from a saved LG proposal, a stock image and two observations. Produces a receiver-limited image or defers. No TV I/O. |
| `--c5-first-replay` | [Offline per-call audio selection](FIRST_EDID.md) from a complete plan. Compares the predicted result with the assembled image and optional readback. |
| `--c5-handoff-replay` | [Offline check before the writer](FIRST_EDID.md) using LG's fresh image, a recognized audio template and optional readback. No saved display layout required. |
| `--c5-route-replay` | Offline stream of recorded or simulated input changes. Uses the same route assessment as the read-only watcher. |
| `--c5-restore-replay` | Offline comparison of current and original input profiles. Returns a classification and, when possible, a predicted digest. No hardware access or publication. |
| `--c5-edid-audit` | Checks the measured setup and exercises a separate recovery process with no EDID writes. |
| `--c5-edid-exercise` | Lab-only publication trial. Requires the original measured C5, stock model and firmware, foreground HDMI 1 with PCM, eARC on HDMI 2, measured secondary input on HDMI 3, known profiles and absent test driver. Can cause HDMI renegotiation on the secondary input. |
| `--c5-native-check` | Guarded profile and restoration rehearsal on the measured eARC setup. Changes the flash-backed model setting temporarily and selects HDMI 3 once. No audio driver. |
| `--c5-native-run` | Guarded eARC trial with the resident driver. The 64-second window covers multiple source selections and formats. The TV owns the driver, sampling, expiry and rollback. No commands or heartbeats from the laptop. |

The observer accepts two matching observations at least 620 ms apart. A read failure, reversed clock, major sample gap or change of receiver, source, profile, service or output invalidates the previous evidence. Failed reads back off up to 30 seconds. Stable observation polls at five seconds plus read time. This is a diagnostic interval. It cannot prevent a player reading an intermediate EDID. It does not enforce a deadline on a player waking from standby.

The observer can examine all four sockets. Only the [EIM experiment](src/device/standalone/exercise.rs) directly publishes profiles in these standalone modes. Its independent guard captures the original profile and recognizes the two exact predicted results. It handles controller loss, timeouts and normal release locally. A different profile, replacement receiver or restarted LG service can make restoration unsafe. The guard then refuses the write. A power failure or hung OS is outside this test.

### How native generation works

1. Check stock PCM, software, audio settings, receiver capabilities and the measured input topology. Arm the configuration guard before asking LG to change `tv.model.edidType` to `TrueHD+dts`. Read back both the value and the database digest. If HDMI 1 still has the original profile, allow one guarded eARC off/on refresh while the driver is absent.
2. Read all four input EDIDs. An inactive socket can still carry the old profile when LG has already prepared the right template. Mark it `awaiting_selection` only if the dynamic template, original or target audio record and speaker data agree. Wait for the real change on selection. A proposed template alone provides no evidence of advertised support.
3. During playback, match the active HDMI socket, decoder, audio clock, driver instance, unmuted passthrough output and a fresh LG output callback. A separate fast sampler and the driver watchdog stay on the TV. The active trial requires confirmed HD-capable eARC throughout. The workstation selects inputs and drives the source like a user operating a remote. It collects logs without directing the supervisor.
4. When the session ends, remove the driver, restore the model, refresh stale LG profiles if needed and check stock PCM and the full saved snapshot. A mere readback of `TrueHD` can miss stale advertisements. In a permanent design, the setting could stay enabled while the driver is healthy. Retain a disable and failure path for withdrawing unsupported formats.

The lab's entry and cleanup checks are tied to measured hardware. The observer and codec checks use socket numbers and the discovered return port. Unit tests cover late source detection across all four ports. HDMI 4 has no live source in these trials. An installed service would need general startup and restoration logic for other topologies.

## Read-only diagnosis after a wake or a switch

The [route assessment](src/device/standalone/policy.rs) in `--c5-watch` and `--c5-survey` distinguishes the current output limit, the selected input and four independent EDID readbacks. The `inputs` array lists HDMI 1 through HDMI 4 in socket order. Each detailed port also has an `advertised` field. This describes the actual CTA audio block, including unfamiliar HD descriptors. Missing or inconsistent LG service records cannot hide a broad input offer in a completed observation.

| Observation | Interpretation |
|---|---|
| `settling` | The first sample after a change, missing read, clock reversal or gap over 12 seconds cannot inherit an earlier stable state. Per-port warnings appear immediately. |
| `await_selection` / `await_lg` | A matching proposal and the previous driver EDID coexist. Wait for selection if inactive, then require a matching driver readback. |
| `hd_on_core_route` | The input still offers HD on an output restricted to core. The first provisional EDID can already have reached a player. |
| `unconfirmed_sink` | The format ceiling is distinct from receiver support. A regular ARC sink reporting only Dolby and PCM or an Optical connection supplies insufficient evidence. |
| `stock` | The selected port has no DTS in its validated EDID, the model is TrueHD and no experimental driver was observed. Check the other ports and original settings separately. |
| `driver_absent`, `driver_with_stock_model`, `unexpected_offer` | Model, module and source-facing capabilities can recover at different times. An inactive socket can also retain a stale DTS offer. |
| `transport_present` | The selected input has an eligible profile, the expected model, a driver and a transport. This can still be PCM. A fresh format event and independent receiver evidence are separate checks. |

Home, a lost source and another app can be observed without selecting an input. The assessment never loads, renews or removes a driver, changes an EDID, changes an input or writes a setting. The separate active playback trial still has its original hardware and duration limits.

### Replaying observations on a Linux host

Run the following in the supervisor directory with local fixture files. The private recordings are excluded from the repository. The packaged [route tests](src/device/standalone/policy/tests.rs) and [restore tests](src/device/edid/restore.rs) generate synthetic fixtures for all four inputs and run with `cargo test --locked`.

```sh
cargo run --locked -- --c5-route-replay < observations.ndjson
cargo run --locked -- --c5-restore-replay < comparisons.json
```

Each route line is a JSON object with `at_us` in microseconds of boot time and a `sample` object. Use a null sample for a missed read. The replay takes its time from the records and never sleeps. Each record is bounded to 64 KiB. It emits one result per record.

| Sample fields | Value |
|---|---|
| `front`, `model`, `driver` | Foreground string (`1` through `4`, `home`, `other` or `transition`), reported model string and numeric driver identity, zero when absent |
| `levels`, `ports` | Four presence values of 0 or 1 and four complete 256- or 512-byte EDIDs encoded as hex strings, both in socket order |
| `menu`, `state`, `info`, `controls` | Sound settings object, ARC state, ARC EDID information and HDMI service control rows as read by the observer |
| `services`, `transport` | Numeric generation tag that changes on a service restart and a Boolean reporting whether the matching clock and transmitter were observed. Supply false if unverified. |

The restoration input is a JSON array of up to 48 comparisons and 64 KiB total. Each entry contains `port`, full hex EDIDs `original` and `current`, Boolean `hd` for the previous offer, `published` for the full SHA-256 digest of its verified readback, and Boolean `same_context` for continuity of the session and connection. A missing receipt or changed context prevents reconstruction. Neither the flag nor matching bytes establish actual ownership.

The [comparison](src/device/edid/restore.rs) checks the original and current CTA structures, socket address, speaker block, exact descriptor list and round trip. It only considers baselines without DTS. An unchanged full image returns `original`. An unchanged audio block under a different layout returns `original_audio`. A verified previous offer can produce `exact_candidate` or `changed_layout_review`. The latter computes a hypothetical digest using the current video layout. All remaining cases return a conflict or input error. **No case returns bytes to publish or authorizes a write.**

### Earlier standalone validation

The Linux builder passed 77 supervisor tests and six packet example tests, formatting and Clippy with warnings denied. Its native executable and the 32-bit ARM release under emulation agreed byte for byte on the following inputs.

| Input | Result |
|---|---|
| 19 legacy recordings | All 2,249 decisions matched the earlier reference digest. All 34 injected faults stopped at the expected observation with the original reason. |
| Eight archived EDIDs | Both targets reproduced all original profile calculations across four sockets and two return modes. |
| 26 route observations | Four ARC recordings supplied before, restricted and restored profiles. The initial selected input offered HD in all four. After restriction both sources matched core. The receiver report still lacked explicit DTS confirmation. The final pair reconstructed a stock eARC view. The harness duplicated each snapshot for stability and supplied the recorded setup's cable roles. These are classification checks, not measured timings. |
| 14 restore comparisons | Four recorded offers on HDMI 1 and 3 under ARC and eARC reproduced the original hashes. Four already-restored cases needed no change. Four simulated session changes returned conflicts. Two other HDMI 3 video layouts, 256 and 512 bytes, required review. Independent audio-block replacement produced the same two predicted hashes. |
| 736 synthetic observations | One simulated hour at five-second intervals, a three-hour gap, a missing read, a receiver capability change, a service restart, driver removal and delayed EDID rollback. A fresh stability interval was required on return. The observer flagged a remaining stale offer on an inactive socket. |

Both releases also rejected empty, oversized, unexpected-field and incomplete route inputs. The simulated hour advanced recorded timestamps. No linked device was put to sleep or woken. These checks establish controller behavior on supplied data. They leave real suspend and wake timing, long playback, automatic repair and boot installation untested.

## Deriving a profile

The table describes the original C5 trial. [Receiver-limited generation](GENERATION.md) derives a separate proposal before publication and recognizes more receiver descriptions. The read-only observer understands both HD offers. The bounded live trial still requires the original measured pair and LG's original broad offer. A regular ARC observation alone cannot confirm receiver support even if the previous eARC report is present.

The [EDID editor](src/device/edid.rs) checks the complete 256 or 512 bytes, checksums, one CTA extension, physical socket address, audio block, speaker layout, timing area and capacity. It preserves other data blocks and detailed timings, updates the CTA offset and checksum and requires an exact reverse transformation. It rejects ambiguous inputs and more than 19 bytes in LG's audio block. Reapplying the same choice gives the same bytes.

| Output | DTS contribution to the source's audio block |
| --- | --- |
| eARC with the measured DTS and HD descriptor pair | LG's source-facing core and HD descriptors `3d1ec0` and `5f7e07` |
| eARC with verified 48 kHz core support only | Six-channel 48 kHz core `3d04c0` |
| Direct ARC or Optical | Core `3d04c0` only. Remove DTS-HD even when LG initially includes it. |
| Missing receiver, unsupported output, PCM input or digital output outside Pass Through | No new advertisement |

ARC receivers can underreport DTS. The tested direct receiver listed only Dolby Digital and PCM. Optical has no capability exchange here. A core candidate without receiver confirmation must remain advisory until support is established. A matching driver profile needs no refresh just because an upstream cache still shows stock data.

## Testing LG's generator

The saved HDMI library matched the live C5. In the offline emulator the two relevant paths behaved differently.

* The built-in stock audio entry uses 13 bytes in a read-only section, with 16 bytes until the next entry. A core-only replacement fits in that span. LG's 19-byte HD version would overlap the next entry. Substituting the 16-byte core entry in the emulator changed only four of 16 cases. Dynamic inputs and the other model's entry were unaffected.
* The dynamic audio list is copied from the supplied per-input data. A direct edit to its working copy disappeared on the next stock generation. Supplying the desired block before generation survived the copy. The saved library reproduced 32 route-conditioned generations across two model choices and two source inputs, including switches back to stock. The test supplied the route externally and restored all 32 built-in entries.

The [follow-up comparison](FIRST_EDID.md) tested both paths through the complete generator and writer with simulated hardware. Both let the policy limit HD before publication in the emulator. A live transition still requires current output evidence before the writer acts. If core extraction from HD becomes reliable and LG's advertising is appropriate for the receiver, re-evaluate the need for a separate EDID editor. The output path would still have to select extraction or native passthrough.

## Playback prerequisite

The [configuration service and mount investigation](CONFIGURATION.md) covers the factory cache, failed saves and the limits of a RAM-backed overlay. Its mount experiments used disposable files in a private mount namespace.

A prior per-input test delivered both formats to the C5 while its decoder remained stopped on the stock `TrueHD` model. In the saved configuration service the `setConfigs` rebuild merges volatile data and then factory data. The existing factory entry for `tv.model.edidType` is a likely reason the earlier volatile request left the effective model at `TrueHD`. The native trial uses the factory setting under a separate guard. The [boot tests](BOOT_RECOVERY.md) describe what happens if power is lost after the setting has been saved.

The test executable and driver are temporary. The model setting can survive power loss. An eventual installation needs an independent failure and disable path, especially if a source reads the advertised capabilities before the driver is ready.

## Native eARC results

The builder passed 63 Rust unit tests and Clippy with warnings treated as errors. The ARM build on the TV matched 2,249 decisions in 19 recordings, stopped at the expected point in 34 fault cases and reproduced eight captured EDID calculations. The ARC and Optical policy remains core-only. This live experiment used eARC.

Changing the model alone left the current audio blocks unchanged. One guarded eARC refresh gave HDMI 1 the expected profile (`dbae8a2490cc`). HDMI 3 retained its stock profile (`2f3ae2a131c7`) until selected. LG then produced `c150d2a9f378` and the source independently read that same EDID on both visits. There were zero direct EDID publications. No HDMI service restart was requested.

The workstation ran two silent streams on HDMI 3 with a return to blanked video and PCM on HDMI 1 between them. The same driver instance accepted both streams. Each row counts only the samples with the expected input codec and rate, unmuted passthrough and eARC active.

| Source | Carrier | Matching samples | Span from first to last | Fresh LG output callback |
| --- | --- | ---: | ---: | --- |
| DTS core | 48 kHz | 16 | 5.45 s | Yes |
| DTS-HD MA | 192 kHz | 17 | 5.82 s | Yes |

The underflow counter was constant across the matching samples for each stream. The TV recognizes the HD transport. The MA designation comes from the source sample. These measurements do not establish bit identity or a receiver listening result.

The C5 ended the session locally after 64.26 seconds, with 2,324 fast counter samples, 129 observations and 43 log checkpoints. Standard input was closed throughout. SSH remained open for telemetry. The driver unloaded, the original configuration hashes, four EDIDs, service identities and sound settings matched, and PCM returned on HDMI 1. Fedora independently observed its stock EDID. No boot service or badge overlay was used.

### Failure cases and test instrumentation

* An early build read the clock twice when starting its retry deadline. An HDMI switch caused an inconsistent observation and an unsigned subtraction overflow. The driver unloaded and the saved model was restored. The HDMI profiles remained stale until a separate guarded eARC refresh and input selection. The fixed retry uses one time sample. A surviving guard can now start its child from its own executable image after the temporary pathname goes away. Five dry watchdog cases passed on the C5 with cleanup during the exercise. The corrected live run discarded two inconsistent observations during input changes.
* The kernel log can roll past the preceding audio event between input changes. An earlier trial stopped when it could no longer verify coverage. The corrected lab observer checks overlapping intervals, never advances past an unverified event and still fails on a true gap. This check supplies independent test evidence. A permanent implementation should use the driver's live state for normal operation and keep log analysis diagnostic.
* LG's display driver logged vblank timeouts during some input switches, including with the audio module absent. The warning flag stayed set for the rest of this boot. The first eARC negotiation populated LG's previously empty ARC fallback label with `AC3`. Neither change altered the active eARC capabilities or saved sound settings.

## Earlier publication experiment

All 48 supervisor unit tests passed on the Linux builder. Running the compiled ARM binary on the TV reproduced all 2,249 decisions in 19 recordings and rejected all 34 negative cases. Replay of eight complete stock EDIDs covered every socket under direct ARC and eARC. Both measured source inputs reproduced the four previously verified target digests. Calculations for disconnected and return sockets were offline only.

With HDMI 1 playing blanked video and PCM, five observations took 338–350 ms each. The observer identified two candidate inputs, the HDMI 2 eARC connection and the unplugged HDMI 4 socket. In a separate 15-second run with standard input closed, the watcher emitted one initial observation and one stability confirmation. The temporary test runner ended that observation.

The publication trial kept the same eARC output throughout and deliberately narrowed the EDID on the inactive source. The TV's controller took all decisions after startup. The workstation separately read the source's DRM EDID and ELD audio capabilities. Each change requested hot-plug notification. The source may briefly lose the display.

| Secondary input | First observation from source | Source EDID SHA-256 prefix | Audio in addition to PCM, AC-3, E-AC-3 and MAT |
| --- | ---: | --- | --- |
| Stock | 0.35 s | `2f3ae2a131c7` | None |
| Both DTS formats | 5.79 s | `c150d2a9f378` | DTS and DTS-HD |
| Core ceiling | 13.24 s | `891304a285b4` | DTS |
| Guard restoration | 27.27 s | `2f3ae2a131c7` | None |

These are sample times from the start of the host observation, including launch time. They do not measure handshake latency. The TV completed eight checks per temporary list. Closing the local controller-to-guard pipe triggered recovery without a release command. All four EDIDs, both configuration hashes, EIM cache, LG service identities, model, controls and settings matched the initial snapshot afterward. The TV remained on HDMI 1 with PCM. No supervisor or temporary directory remained. This test exercised capability changes without sending DTS audio, loading a module or changing the physical output.

## Why the Dolby comparison matters

The stock direct ARC captures on HDMI 1 and 3 contained `26 095707 150750` (PCM and AC-3). In the stock Optical control the HDMI 3 source saw `2c 095707 150750 570701 670407`. Its valid ELD reported the last descriptor as MLP (Dolby TrueHD), eight channels at 48 kHz. The original eARC list on the same input ended in `675400`.

[LG's webOS 25 output table](https://kr.eguide.lgappstv.com/manual/w25/w25_us25/enga.html) lists Dolby Digital over Optical for a TrueHD HDMI input, and Dolby Digital, Dolby Digital Plus or Atmos over regular ARC, subject to model and receiver support. Only eARC lists TrueHD as an output. The source's EDID describes acceptable HDMI input. It cannot prove which format reached a downstream receiver.

### Stock TrueHD with Optical selected

On this C5, Pass Through can still request a Dolby Digital encode. An offline trace ran the saved, unmodified LG audio library and kernel routines with no DTS policy. The HDMI 3 reference was a stock AC-3 recording. Its source saw the Optical EDID above and the TV reported direct output with mixing disabled. The TrueHD inputs below are simulated.

In `libumi`, `setOutputTypeForPassThrough` checked the re-encode priority and took the Dolby path for TrueHD. The Optical codec and mix selectors supplied the five values for `Sndout OPTIC Outputtype`. A separate execution of LG's driver received those exact values.

| Input | Optical mixer request | Driver action |
| --- | --- | --- |
| TrueHD or TrueHD Atmos | `2 2 0 0 1` | MAT decoder, mixer, AC-3 encoder, Optical at 48 kHz |
| Dolby Digital Plus | `2 2 0 0 1` | AC-3 encoder to Optical at 48 kHz |
| Dolby Digital with matching decoder information | `2 2 0 0 0` | Direct compressed output, no encoder |
| PCM | `2 1 0 0 1` | PCM output, no encoder |

For both TrueHD labels the driver issued `codec=ac3` to the encoder and connected the mixer to the encoder and the encoder to Optical. The same result held across two decoder slots, two HDMI channel readbacks and ten decoder information values per label. These are repeatability checks of the control path. Hardware calls and status replies were simulated, with an encoder available. No DSP frames, output channel count or receiver lock were measured. No TV-side tracing or software change was needed.

### Live confirmation on HDMI 3

With the stock TrueHD model, Pass Through and Optical selected, the C5 converted TrueHD to Dolby Digital. The receiver displayed Dolby Digital on its Optical input. The test used the TV's normal input and sound selectors. No test driver, supervisor, model override or EDID editor was loaded. Both the TV and the source reported the original Optical profile on HDMI 3 (EDID digest prefix `08cd84dc0e43`).

* Fedora played 30 seconds of silent 48 kHz TrueHD directly to the TV. The HDMI link carried MAT at 192 kHz. The separate HDMI output to the receiver was left alone. The source verified the stream digest and live ALSA parameters.
* The C5 reported TrueHD after 0.63 s. At 1.01 s its decoder reported PCM output and the Optical transmitter reported `DD` with mixing enabled. All 73 observations from then through 29.80 s agreed. The Optical underflow counter rose during startup and stayed at 68 after lock. The driver's fresh Optical callback confirmed AC-3 at 48 kHz. ARC and eARC were inactive.
* The generated file decoded locally as 5.1 in every frame. The C5 reported two channels at both the decoder input and its PCM output. During a second 30-second run with the same stream, the receiver's input channel display confirmed **Dolby Digital 2.0**. The TV reported DD from 1.04 s through the final observation at 29.75 s. The underflow counter was stable after lock.

The Optical callback alone cannot distinguish these cases. The earlier direct AC-3 control with a verified 5.1 source also logged `OPTIC ac3 2 ch 2 acmod 48000 Hz`, even though LG's decoder reported six source channels and the output used passthrough. The receiver reading establishes stereo for this TrueHD sample. The test does not identify where the channel count changed or establish how other TrueHD encodes behave.

After playback, the original HDMI input, sound settings including output history, stock EDIDs on all four sockets, configuration hashes and EIM cache matched the baseline. The source recovered its original HDMI profile and the TV resumed PCM on eARC.

Preserve the existing Dolby descriptors. The [DTS-HD checks](VALIDATION.md) have not established an equivalent automatic extraction path for this C5. Advertise only the core on direct ARC and Optical until the complete incoming HD to outgoing core path is verified.
