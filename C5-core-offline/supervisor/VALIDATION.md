# C5 validation notes

The test C5 runs a 32-bit ARM userspace with kernel `5.4.268-329.ptl4tv.5`. HDMI 1 carries an Onn playing NHK World. The Fedora HDMI 3 output supplies silent, verified DTS core and DTS-HD MA samples. HDMI 2 connects to a Yamaha RX-V571 for ARC or through a powered OREI HDR-927U for eARC.

## What the recordings cover

The workstation replays 19 cases derived from earlier Python sessions. They cover four ARC sequences, five eARC health and settings sequences, four rapid returns, three mixed or longer sequences and three EDID or reconnection histories. Some exercise different parts of the same capture. The translator aligns decoder observations with the closest clock sample and supplies the known route where a historical event only recorded the EDID.

The verifier checks the expected actions, output formats, update counts and terminal release. Linux, emulated ARM and the C5 produced the same 2,249 replies. The decision digest also matches the earlier Rust policy running with the Python adapter. Linux and emulated ARM rejected 34 injected faults at the offending observation. Playback timing and recovery after a physical disconnect still require hardware tests.

## Native C5 experiments

The [40-minute endurance run](ENDURANCE.md#hardware-results-on-firmware-333169) kept the same driver loaded through DTS core, PCM and DTS-HD MA. Both timed streams passed. The automatic final PCM assertion found a sleeping source. A separate check after waking it verified normal 48 kHz PCM and the complete stock configuration.

The [idle initialization test and startup ordering analysis](IDLE-STARTUP.md) cover the no-signal case separately from the PCM and encoded playback trials.

The [late-loading hardware trial](DECODER-RETRY.md#hardware-trial) starts each silent HDMI stream with the module absent. Both DTS core and DTS-HD MA reached a fresh eARC output callback after rejection, insertion, codec selection, decoder start and one reevaluation of the existing audio output. This tests recovery on a running set. The separate first-EDID and boot-order questions remain open.

The [standalone repeat](DECODER-RETRY.md#standalone-recovery-on-a-running-tv) started a fresh Rust worker after the rejection. DTS core recovered on HDMI 3 and a real DTS-HD MA film recovered twice on HDMI 1. The C5 made all retry decisions locally. The final cases passed the unload, model, EDID and PCM checks. The report includes the earlier stop race and idle PCM anomaly.

The same static Rust executable ran the controller and its independent guard processes. Preflight compared the firmware, stock module digests, audio driver and HDMI state. The read-only inspection, compatibility rehearsal, self-unloading diagnostic and active PCM control passed. The guard exercise covered release, closed control pipe, heartbeat expiry, malformed message and absolute expiry with continuing heartbeats.

The following results use the C5's driver callbacks, carrier and decoder status, steady output checks and independent source readbacks. They establish TV-side behavior. No one listened to these silent clips or independently inspected the Yamaha display during this migration.

| Native eARC exercise | Result |
|---|---|
| Individual clips | DTS core at 48 kHz and DTS-HD MA with a 192 kHz HDMI carrier. Each held for over 3.4 seconds. |
| HDMI 3 → 1 → 3 with each format | PCM on HDMI 1, then a fresh encoded callback on HDMI 3 using the original driver instance and continuing Fedora stream. |
| Rapid eARC Off → On with DTS-HD MA | Two 192 kHz callbacks from one driver. After the second callback the carrier held for 2.75 s. |
| Rapid eARC Off → On with DTS core | Two 48 kHz callbacks from one driver. After the second callback the carrier held for 2.73 s. |

The first native toggle stopped while LG still advertised a reduced HDMI 3 profile. The model and configuration hashes had already returned to stock. A guarded template refresh and one stock input cycle cleared the stale record. Rust now recognizes that specific disabled record, checks the other inputs and the ownership of the settings, and performs the refresh when needed. During subsequent stops, recovery and post-test comparisons completed automatically.

The physical Off transition can follow the menu's On reply. For this test the controller waits for the reduced EDID and hardware Off, arms a provisional callback only after LG reports eARC activation, and requires the measured receiver profile and matching physical carrier on return. A verified provisional callback updates the acceptance count once. An additional callback while the route is suspended still stops the test.

After each successful trial the driver was absent. The model setting, two configuration file hashes, service identities, four physical EDIDs and LG's control records matched the preflight snapshot. The source readbacks were checked independently. NHK World resumed on HDMI 1 with PCM.

The Yamaha supplied non-UTF-8 bytes in its HDMI vendor data. The direct ARC preflight caught that before driver loading. The cable reader now looks for a single valid 5 V status field in the raw report. After changing receivers, HDMI 3 still had the previous receiver's EDID until it was selected. A guarded stock selection now handles that specific mismatch before the active trial.
The same socket-to-driver mapping covers all four physical sockets. The active ARC test observes 5 V at each source after publication and uses LG's reported return channel. The guarded test writes only to measured source profiles. Earlier cable recordings showed no drop on the Onn during OREI reconnects. They cannot predict how an arbitrary device will respond.

The ARC/eARC migration build passed 23 unit tests and Clippy with warnings denied. The recorded decisions have SHA-256 `68d739b73e753669c2bcef9f93b8abc0805d579b2eeeb8a12948d47f12d5abca`. Another 445 decisions from three direct ARC recordings matched between Linux and emulated ARM. These are additional replays of the hybrid sessions below.

## Native direct ARC experiments

The direct source profile advertises PCM, AC-3 and DTS core. The supervisor samples the cable after LG changes the HDMI 3 EDID. A first attempt stopped during publication. On the successful retest the C5 observed a 5 V pulse and the supervisor waited 1.39 s, including 620 ms of stable presence, then checked the EDID and ownership again.

| Transition | Result |
|---|---|
| HDMI 3 → HDMI 1 → HDMI 3 | The same Fedora stream and driver passed through PCM and returned to DTS core. A fresh 48 kHz callback was followed by 2.69 s of stable output. |
| Pass Through → Auto → Pass Through | One driver, two 48 kHz DTS callbacks. The lab source reopened only after the TV and both sources agreed on the restricted ARC profiles. |
| ARC → TV Speaker → ARC | One driver, two 48 kHz DTS callbacks. Rust verified the original speaker selection and output history. |

Both settings comparisons started with a temporary silent PCM control from Fedora. After the first DTS lock, Fedora played until the link changed. It then closed and reopened on the verified core-only profile. The lab player was controlled by the workstation. The supervisor did not restart the driver.

The earlier Auto attempts exposed a missed restart deadline and extra input starts before playback. The new check observes the 5 V line during the existing settling interval. A source that leaves the TV with a stale DTS label can still trip a startup guard. The test controller stops and restores stock in this case. The PCM control isolates this condition for comparison and is not an unattended recovery strategy.

A speaker transition also exposed a sampling issue. Rust now queues the direct ARC observations taken during blocking LG calls and checks them in order. A missing intermediate observation still trips the counter limit. If the queue fills, the test stops.

## Earlier live comparisons with the Python device adapter

The initial Rust policy used a Python adapter on the C5. The direct ARC tests measured elapsed time from the return request to a fresh encoded callback. Settings changes included opening the source again.

| Direct ARC transition | Python policy | Rust policy with Python adapter |
|---|---:|---:|
| HDMI 3 → 1 → 3 | 0.496 s | 0.397 s |
| Pass Through → Auto → Pass Through | 7.766 s | 7.708 s |
| ARC → TV Speaker → ARC | 8.114 s | 8.191 s |

These small differences run in both directions. In both settings tests LG regenerated the HDMI 3 profile and the supervisor authorized one repair. One earlier speaker test showed that the service can retain a stale proposal after the actual EDID has returned to stock.

On eARC the hybrid system kept one driver through 12 playback windows in 83 seconds, including DTS-HD MA, DTS core, TrueHD, PCM, pauses and seeks. Rapid Off → On tests produced two encoded callbacks per test. Physical activation followed the provisional callback by 409 ms for core and 181 ms for MA.

## Optical on the C5

The test routes the TV's optical output directly to AV4 on the Yamaha RX-V571. The HDMI 2 OREI stays connected for the return to the original eARC setup. The test fixture requires that known return path. A standalone optical implementation should work without an HDMI receiver. The optical cable supplies no receiver capability report to this controller.

The [Rust checks](src/device/optical.rs) observe HDMI data and clocks, decoder ownership, the optical transmitter, ARC mute, hardware eARC status and fresh output callbacks. A separate process restores the sound output and previous selection. The controls and DTS trials use the original Pass Through setting. The optical transmitter's sample rate and channel count fields read zero even during confirmed PCM and Dolby Digital. The callback identifies the 48 kHz stereo transport. Its two channels do not describe the number of speakers in the encoded stream.

| Source | Evidence |
|---|---|
| NHK World on HDMI 1 | The listener confirmed normal sound on AV4. The automated control produced a fresh OPTIC PCM callback, held a live carrier for four seconds and returned to eARC. |
| Silent 5.1 AC-3 on HDMI 3 | The C5 reported six source channels, a fresh OPTIC AC-3 callback and Pass-Through with mixing off. The optical underflow counter stayed fixed during the eight-second observation. |
| Muted DTS core with the HDMI return driver | Fedora confirmed a 48 kHz non-PCM stream. The C5 input and decoder were active for 21 sampled readings, but the decoder stayed muted. There were 41 output calls, zero matches and no optical DTS event. |
| Muted DTS core with the optical driver | The TV accepted event 5 for the active decoder and output 2. Three runs sustained optical Pass-Through for 6.125 s, 15.042 s and 15.035 s. The underflow count rose during startup and held at 40, 41 and 40 respectively during the steady intervals. The observer confirmed that the Yamaha held DTS on AV4 during the third run. |
| Audible DTS core sync test on HDMI 3 | The listener heard all eight cues clearly and in sync with their flashes on AV4. The C5 held DTS core for 16.065 s. The underflow counter stayed at 41 throughout the steady interval. This checks subjective sync on the tested channel. It does not measure absolute latency or verify the full speaker layout. |

The initial DTS probe stopped on an unresolved HDMI label before the decoder started. The monitor now tolerates a short interval for the idle decoder to acquire a format. A label with no clock or a muted decoder never qualifies as output. The follow-up captured the blocked route.

In offline replay, the C5's optical mixer selected the 0x02 mask. The firmware identifies the optical transmitter as output 2. In both decoder slots the original policy left the compressed path disconnected. Applying the [test policy](../optical/README.md) connected the renderer and mixer and accepted a simulated output event 5. The stock and modified C builds use the same imports and module ABI. The local rebuild of the unmodified driver matched all sections of the reference module except the .comment section containing the compiler version string.

### Live optical driver checks

The first attempt with the optical driver stopped before playback because Fedora had yet to finish reading the HDMI profile. The workstation now retries that read within the original source deadline. All three successful silent trials saw the expected profile on the first read.

The 15-second trials required a clocked 48 kHz DTS input, one active unmuted decoder, the optical transmitter in Pass-Through, ARC closed and muted, and eARC off. The C5 accepted one matching event per trial. In the first 15-second run the OPTIC callback followed 20 microseconds later. The firmware prints `???` for the codec in that callback. The supervisor requires the corresponding numeric status, matching decoder and output, and a fresh callback. A bare `???` or the HDMI input label alone cannot pass.

The optical mixer field remained 1 during DTS and read 0 during AC-3. The optical status also retained the requested PCM type during DTS. These readings make independent confirmation at the receiver useful. The lab has no return telemetry from the optical cable.

The first three sync trials stopped before the tones. LG had already counted a decoder start while the input was idle. Two more starts during acquisition exceeded the original limit of two for the entire session. Neither preparing the file earlier nor shortening the initial unframed silence eliminated this sequence.

The first Optical-only supervisor allowed one idle start before requesting playback. It required an unclocked input, both decoders stopped and muted, isolated optical PCM and no prior driver action on the stream. The successful audible run had zero idle starts and two playback starts. The later resident trials below exercise startup after HDMI renegotiation.

The source now sends verified silent DTS frames while waiting for the supervisor. After a quarter second of steady output the supervisor checks the decoder and fresh optical callback before releasing the tones. The final check requires 16 seconds of stability and the same callback. The successful run had one acceptance and the OPTIC callback followed 21 microseconds later. The Fedora clock recorded eight flashes. Their local rendering offsets ranged from 0.62 to 20.54 ms. These offsets exclude the television and receiver.

The optical build passed 31 unit tests and Clippy with warnings denied. The 2,249 recorded decisions still matched on Linux, emulated ARM and the C5. The first two targets also rejected the 34 injected faults. After each hardware attempt the driver was absent, both source profiles matched the baseline, the TV's settings, database hashes and four HDMI profiles matched their original values, and NHK World was playing on HDMI 1 with PCM over eARC.

The initial Optical experiment used a controlled DTS core source. LG's generated profile still advertised DTS-HD to Fedora on Optical.

### Optical EDID comparison

Replacing just the audio block in the saved stock HDMI 3 profile reproduced the entire EDID Fedora read during all three muted trials. Two offline reconstructions of that same capture passed checksum and exact restoration checks.

| Candidate | Audio block | Effect |
|---|---|---|
| Reuse the ARC filter | `2c0957071507505707013d04c0` | Adds 48 kHz DTS core and removes LG's original MAT descriptor. |
| Preserve the original descriptors | `2f0957071507505707013d04c0670407` | Adds only the 48 kHz DTS core descriptor. Leaves eight bytes of space in the CTA extension. |

Both exclude DTS-HD and preserve every non-audio block. We selected the second option for the resident tests because it keeps LG's original non-DTS descriptors.

## Resident Optical and eARC

One resident C module handles the two HDMI return modes and Optical. The C rule tests cover both decoder slots, unsupported combinations and stale output events. The two driver builds matched byte for byte. An unload check verified the eight original module references. The C5, Linux and emulated ARM replayed the same 2,249 ARC and eARC decisions from 19 recordings. Both offline builds stopped on all 34 injected errors. The recordings predate Optical support. Live Optical tests and separate policy tests exercise that path.

The reference setup kept the eARC adapter connected on HDMI 2. The workstation controlled a silent HDMI 3 player and independently read EDID on both HDMI 1 and HDMI 3. Each trial checked the output menu, transmitter, decoder and driver status on the TV. These measurements do not establish receiver lock, audible continuity or lip sync. Direct ARC was checked offline in this round.

### Results with the player stopped for each change

| Step | C5 status | Stable interval | Decoder starts after request |
|---|---|---:|---:|
| Start on eARC | DTS-HD at 192 kHz | 3.37 s | 1 |
| Switch to Optical | DTS core at 48 kHz | 3.38 s | 1 |
| Close and reopen on Optical | DTS core at 48 kHz | 3.38 s | 2 |
| Return to eARC | DTS-HD at 192 kHz | 3.38 s | 2 |

One owner remained throughout. The C5 emitted four distinct output callbacks. The corresponding underflow counter stayed constant in each measured interval. It can increase between intervals while the player is closed. The TV can retain the last format and even a clock after the player closes. To reopen a starved stream the fixture requires a confirmed source shutdown and rising underflows. The next stream must produce new evidence.

The selected input and the inactive source both returned the same core-only DTS audio block on Optical. The inactive profile preserved a prior speaker allocation, so the complete EDIDs differed. LG can expose its own broader profile briefly before the supervisor applies both overrides. The source waits for readback before selecting a format. An uncontrolled player may read the intermediate profile. The module rejects DTS-HD on the optical transmitter.

During development LG restored an inactive port's control record but kept its Optical EDID. An explicit restore of that port recovered the original profile. The supervisor now checks the actual EDID, recognizes its own exact per-port override, verifies the eARC sink and republishes the matching eARC capabilities. Both sources read these back on the successful return. Cleanup also handles this retained profile after the driver has exited. All four EDIDs, source readbacks, sound menu, model setting, database hashes and PCM on HDMI 1 matched their baselines afterward.

### Switching with a live DTS core stream

The controlled player was still sending core when the supervisor requested each sound change. Once LG accepted the request, the player closed and waited for source readback before reopening. The test exercised driver residency and format recovery. A continuous audio path across the interruption and an arbitrary player's own recovery behavior remain untested.

The same driver completed the 55.65-second trial with 2,019 samples and six verified status events.

| Event | Evidence |
|---|---|
| 1 | Initial eARC core stream at 48 kHz. |
| 2 | Last frames of the previous stream reached Optical 263 ms after the menu request. HDMI 3 dropped its connection signal briefly. |
| 3 | Fresh Optical core stream after both sources read back the filtered profiles. |
| 4 | A second independent Optical lock after the source closed. The C5 still reported DTS, 48 kHz and nonzero clocks while the transmitter ran out of data. |
| 5 | Final frames reached HDMI return 256 ms after the return request. |
| 6 | Fresh eARC core stream at 48 kHz after both source profiles recovered. |

Each new stream had at least 3.37 seconds with a stable underflow count. The profile checks completed 5.63 seconds after the switch to Optical and 8.19 seconds after the switch to eARC. These times include deliberate waits in the test. They are neither lip-sync offsets nor seamless playback times.

The first live attempts exposed three reasons to stop. The source link can pulse during an early callback. LG can issue seven routing matches in one sample. The upstream diagnostic also omits acceptance messages after the fifth. The supervisor requires the previous core stream, the same decoder and the target transmitter's callback to classify the early event. It waits for both connections before proceeding. Only a recent core handover can use the eight-match sample limit. The normal limit stays at five. The C module records up to 32 acceptances. Recompiling the logging change altered one byte of executable code. A repeat with the player stopped during changes also recovered DTS-HD on eARC.

### Optical startup

Selecting an input and updating its profile can start the decoder before the player is open. The C5 can retain a DTS label and a muted decoder with no sample rate or HDMI clock. The startup check separates up to four idle starts from at most two attempts to acquire the new stream. It requires a known profile, no previous accepted event, bounded counters, a new match and a fresh optical callback. Any further decoder start after acceptance ends the test.

Two standalone silent runs reached this stale state with one idle start. The first had no prior routing matches. After the source opened, the C5 reported one new start, a core acceptance and a matching Optical callback 18 microseconds later. It held DTS at 48 kHz for 16.077 seconds with no increase in the underflow count. The final run began with two prior routing matches and zero acceptances. It acquired a new lock and held it for 16.013 seconds. Settings and both source profiles returned to their original state. Startup here means opening an HDMI stream. These tests do not install a boot service or power cycle the TV.

The final Rust build passed 37 unit tests and Clippy with warnings denied. Rebuilding the staged Rust sources in a fresh directory produced the same ARM executable as the live switch and final startup checks. The stopped-player DTS-HD checks preceded the last adjustment to the live core handover limit.

## Can the C5 extract the embedded core?

**No automatic extraction was observed on Optical.** Direct ARC remains unverified with an HD input. Both outputs should continue to advertise only core within the DTS family. Full MA passthrough on capable eARC receivers is unchanged.

### Matched Optical inputs

Fedora fed the same HDMI input on firmware 33.31.69. The controller verified the source endpoint, HDMI capabilities, audio format and carrier digest. The two runs used identical broad EDIDs with both DTS descriptors. The test kept LG's Optical output open and connected while disabling its light through the stock mixer. Both the light control and the output status reported off. The diagnostic checked the light repeatedly, kept ARC and eARC inactive and used the existing sound, driver and model rollback processes. No new audio route was allowed by the C driver.

The test unpacked 96 silent MA bursts. Each contained a 2,012-byte core and 80 bytes of extensions. Concatenating the 96 core frames produced the same 193,152 bytes as FFmpeg's core filter. The control sent those exact frames in DTS core bursts. The HD trial sent the original MA bursts. Both decoded to silence on the workstation.

| Input | HDMI lock | LG HDMI processor | Optical result |
|---|---|---|---|
| Extracted core | 48 kHz for 3.679 s | Type 11, 2,012 bytes per frame | Pass-Through, one fresh accepted event 5 on output 2 and a 48 kHz callback |
| Original MA | 192 kHz for 3.644 s | Type 17, HBR, 2,092 bytes per frame | PCM mode throughout lock, no new format event or acceptance |

The times measure continuous input lock. The core output took additional time to enter passthrough. In two samples of the HDMI processor's elementary stream counters, the core count increased by 32 frames and 64,384 bytes. The HD count increased by 96 frames and 200,832 bytes. This is consistent with retaining the full HD payload at that stage. Those counters can stop while the separate bypass path is active. They cannot measure bytes on the optical cable. PCM is the reported output mode. No PCM decoding, audible output or receiver behavior was established by this isolated test.

The diagnostic initially stopped at the silent PCM lead-in, then on the control's first valid DTS callback because the idle check was still active. The revised version allows provisional labels only before lock, measures starts from the pre-playback baseline and verifies the optical callback in the core control. A separate preflight stopped before loading the module when the idle player exited. Only the two completed runs above count toward the comparison.

### LG's output selection and stock checks

The workstation replayed LG's saved ARM audio selection routines with synthetic input labels and receiver capabilities. It supplied stand-ins for the receiver, logging, C++ helpers and mixer transport. Both DTS and DTS-HD MA labels selected Optical codec 4. With the DD and PCM capabilities reported during the earlier direct Yamaha ARC tests, the HDMI return selection ended at PCM. A hypothetical sink advertising DTS alone selected codec 4 for MA. An MA-capable sink selected the HD value. Choosing a label does not transform the compressed frames.

The Optical and regular ARC setters both built five-field requests for codec 4. In the saved kernel, the stock output controls returned an error for these requests before routing. The corresponding PCM requests succeeded. This held for both decoder slots, both mix options and both input codecs across 32 cases. Decoder admission was assumed. The tests did not send alternative control values to a live TV.

A further 48 combinations covered the three output types, two slots, both input codecs, simulated core and HD events and the driver rules enabled or disabled. An HD decoder did not accept a core event on either output. Optical excluded HD routing. The C module shares a return mask between ARC and eARC and can accept an HD event there if the supervisor's restrictions are absent. A shared mask cannot establish a valid HD transmission over legacy ARC. Keep the direct ARC profile limited to core. The OREI remained connected throughout, so these ARC results are offline evidence only. A direct Yamaha test would require separate protection against forwarding an unmodified HD signal.

The final diagnostic build passed 39 Rust tests and Clippy. All 2,249 decisions from 19 recordings matched on the host, emulated ARM and C5. Both offline builds stopped on all 34 injected errors. Both completed Optical runs returned to matching baseline snapshots with the driver absent, original model and database hashes, original EDIDs and selectors, HDMI 1 PCM over eARC, and advancing NHK World video. The results leave open whether another firmware path could extract a core.

### Admitting the DTS mixer request on Optical and regular ARC

Allowing the request alone did not select a core extractor in the saved C5 code. In 64 offline comparisons, the original setter rejected DTS. For the paired runs, the workstation allowed the setter to copy a PCM request, then changed only the codec field to DTS at the routing dispatcher's entry in the emulator. LG retained the requested DTS value in the descriptor. Its next conversion routine logged an unsupported output and selected PCM. Each pair produced identical routing arguments, modeled connections and DSP property writes. The matrix covered two outputs, both decoder slots, core and MA inputs, both mix options, initial and repeated selection, and the resident routing rules enabled and disabled. HDMI input setup was held constant within each pair.

The control numbers have different meanings at different layers. The mixer uses 4 for DTS. Supplying 4 directly to the lower encoder routine selected MAT. Separate classification checks reproduced nonzero results for known AC-3, E-AC-3 and AAC combinations. Across 21 synthetic input tags and both mix options, the DTS request gave the same classification as PCM. The modeled HDMI codec, mode and final data-drop value for Optical also matched the earlier captures for standalone core and MA.

In 16 additional offline pairs, forcing the bypass route for either request only changed the HDMI input's data-drop setting after startup. The MA input retained its HD codec, high-bit-rate mode and 192 kHz rate. The generic 48 kHz output setup appeared for both core and HD. That field cannot confirm the payload. No output status event was supplied.

The saved DSP connection graphs put HDMI output 1 on the encoded bypass path and output 0 on the decoder path. The bypass module forwards its input buffer. The separate main-path event sets the same `bypass-reform` flag for both DTS and MA. The matching handler skips reformatting when that flag is set. Neither of the two checked DSP reformatter registries includes a DTS handler. The HDMI parser has a DTS frame-size routine, which by itself does not establish that a core gets separated and repacked.

These are host-side replays and targeted firmware checks. They do not execute the DSP firmware or measure a signal on the receiver. No modified mixer command was sent to a live TV. Keep regular ARC and Optical limited to source-supplied DTS core. A future extraction test needs evidence of core-sized data and new DTS bursts after conversion, before enabling a physical output. The earlier matched sample provides a reference of 2,012 core bytes per 2,092-byte MA frame.

### HDMI packet processing

The [packet replay](PACKETS.md) compares LG’s saved DTS frame-size logic with a standalone Rust converter. It covers the two full generated clips, independent decoder vectors, and the difference between the parsed and passthrough paths. It does not change the live driver or the advertised formats.

## HDMI detail banner

On firmware 33.31.69, the HDMI service could distinguish both DTS formats while LG's decoder and badge fields reported an unknown codec. Each completed HDMI 3 run used a verified silent Fedora stream and the same eARC route. Dolby Digital used the stock TV. DTS core and DTS-HD MA used the guarded temporary model and resident driver. The HDMI application, its UI resources and the reporting services were unchanged.

| Source | HDMI input mode | Decoder codec and codecSrc | HDMI service codec and badge field | Observed expanded panel |
| --- | --- | --- | --- | --- |
| Dolby Digital | `ac3` | `ac3` | `AUDIO_CODEC_AC3_DOLBY` | Dolby Audio logo |
| DTS core | `dts` | `unknown` | `AUDIO_CODEC_UNKNOWN` | No audio badge |
| DTS-HD MA | `dts_hd` | `unknown` | `AUDIO_CODEC_UNKNOWN` | No audio badge |

For each row, all 35 samples after the first four seconds agreed. The matching driver input, active decoder slot and unmuted eARC output were checked. The Optical transmitter was inactive. Each completed DTS run also had an accepted eARC format callback. The driver identified the HDMI transport as DTS or DTS-HD while the active decoder reported `UNKNOWN`. LG's service marked the decoder resource as `NONE` and rendering as unready. This makes decoder readiness an unsuitable requirement for identifying a confirmed passthrough stream.

The comparison used the foreground HDMI app and its matching TV audio resources. The service `com.webos.service.extinputs.hdmi/status` supplies `signalInfo.audio.input.mode`, `signalInfo.audio.decoder.audioInfo` and `dingbatAudioInfo` for each app. Its `getCurrentAudioCodecType` agreed with the badge field. The separate UTP interface used by the application returned “No resource” for the tested external IDs from the diagnostic client. We did not intercept the app's subscription. The observer checked the actual detail panel. LG accepted the existing `toggleInfo` launch parameter during both completed DTS runs.

The first HD attempt after core ended before the panel request when the supervisor could no longer verify audio log coverage. The TV restored its stock state. A fresh session completed the HD run with callback verification before the cue. All sessions restored the model, configuration hashes, EIM cache, four input profiles, original settings, HDMI 1 and PCM over eARC. The driver was absent after recovery.

### Offline label check

The unmodified `inputAudioInfoUpdated` function from LG's detail controller ran offline with a monitored input and simulated UI bindings. With the actual reports it reproduced all three observed outcomes. A trial fallback changed only unknown badge values when the current HDMI input mode and verified active stream agreed. Across the same 105 samples the labels became Dolby Audio, DTS and DTS-HD respectively. The fallback left unknown values alone for missing audio, lost video, mismatched or absent input information and a muted decoder. This was a label-selection test. No live UI change was made.

Use generic DTS-HD for a confirmed HD input. The input mode alone cannot identify MA or DTS:X. The installed controller already selects DTS-HD for MA, generic HD and Express. Both explicit `AUDIO_CODEC_DTS_X_P1` and `AUDIO_CODEC_DTS_X_P2` selected DTS:X in synthetic checks. Preserve explicit codec reports.

## Temporary HDMI badges

A single-input [QML prototype](../badges/README.md) was tested with the native HDMI 3 detail panel on the C5. The audio firmware, installed controller and app permissions stayed unchanged. When the TV resumed its preloaded copy, it skipped reading the new QML. A short guarded pause of app preloading allowed a fresh launch. The panel could not call the diagnostic status service. Instead the lab controller published two successive hardware-confirmed format observations to a short-lived record in RAM.

| HDMI input | eARC observation | Expanded panel |
| --- | --- | --- |
| DTS core | DTS at 48 kHz, unmuted | DTS |
| DTS-HD MA | DTS-HD at 192 kHz, unmuted | DTS-HD |
| Stock Dolby Digital | AC-3 at 48 kHz, unmuted | Original Dolby Audio logo |

The observer confirmed all three labels. Reading the record only after opening the panel caused a visible delay. The updated version collects evidence while the selected input is active. After the stream settled, the observer confirmed both DTS badges appeared together with the resolution. The UI logged a ready entry when the panel opened, with the label already resolved about 6.2 seconds earlier in each timing check. That interval reflects when the test opened the panel. The check measured readiness before opening. It did not measure the panel’s rendering latency. Before the two readings arrive, or after a change of format, the panel can still be blank.

The lab checked the original controller digest, preloading marker, temporary view removal, model guard, driver removal, settings, configuration hashes, four EDIDs and the return to PCM. The DTS trials used the earlier guarded model change, which can write flash during testing. No permanent installation was made. Only the HDMI 3 test case ran on hardware. Source sessions and timing are still coordinated from a workstation.

### DTS:X demo

The public [Kodi Samples](https://kodi.wiki/view/Samples) Gravity demo was identified by FFprobe as DTS-HD MA + DTS:X and by MediaInfo as XLL X, eight channels at 48 kHz. The first 96 frames decoded to silence for both the core and the lossless program. For the complete 86.805-second presentation the Fedora player sent all 8,138 bursts to the C5 HDMI cable and clocked video from the HDMI transmitter. Extracting the encoded payload from the prepared bursts reproduced the full original compressed audio by SHA-256.

All 112 TV observations reported DTS-HD at 192 kHz with passthrough and no increase in the eARC underflow count. The accepted callback and the input mode matched the regular MA control. The panel had DTS-HD ready at opening. The receiver displayed DTS-HD MSTR and the listener confirmed normal playback. This establishes successful playback of the compatible soundtrack. The source-side comparison ends before the TV input. There was no capture of the outgoing compressed data and the receiver could not decode DTS:X, so survival of the object metadata remains unverified. Retain the generic HD badge until a reliable distinguishing signal is available.

## Limits

These are short supervised experiments. The hybrid tests document earlier behavior. The native tests only cover the cases identified above. The full physical cable, Bluetooth and display-mode matrix has not been repeated with every Rust revision. The extended listening and soak test remains deferred. Recordings, workstation tools and private device inputs remain on the development machine.
