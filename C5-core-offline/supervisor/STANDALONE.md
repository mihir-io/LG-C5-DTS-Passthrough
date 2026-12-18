# Standalone EDID management on the C5

On firmware 33.31.69 the TV can identify the route, build a profile per HDMI input, publish a temporary change through LG's external input manager (EIM) and withdraw it without a command from the host. The active test covers an inactive input with a verified eARC receiver. Full unattended DTS playback still needs a way for the C5 to accept the incoming stream without a saved model change.

## What runs on the TV

The [Rust observer](src/device/standalone.rs) reads LG's foreground, digital sound output, per-input audio choices, HDMI 5 V lines, receiver capabilities, HDMI service records and driver EDIDs. It derives the return port at runtime. Its observation of a live HDMI transport requires an input clock and the matching audio output. It cannot confirm that an external receiver decoded a stream.

| Mode | Scope |
| --- | --- |
| `--c5-watch` | Read-only observation until stopped. No stdin, workstation heartbeat, global deadline, input selection, settings changes or module load. Reports a change, then reports when it settles. |
| `--c5-survey` | Five samples from the same observer. Requires stability at the end. |
| `--c5-edid-replay` | Offline calculations only. Reads a bounded JSON array of captures with a socket number, hex data and an HD choice. It performs no hardware operations. |
| `--c5-edid-audit` | Checks the measured setup and exercises a separate recovery process with no EDID writes. |
| `--c5-edid-exercise` | Lab-only publication trial. Requires the original measured C5, stock model and firmware, foreground HDMI 1 with PCM, eARC on HDMI 2, measured secondary input on HDMI 3, known profiles and absent test driver. Can cause HDMI renegotiation on the secondary input. |

The observer accepts two matching observations at least 620 ms apart. A read failure, reversed clock, major sample gap or change of receiver, source, profile, service or output invalidates the previous evidence. Failed reads back off up to 30 seconds. Stable observation polls at five seconds plus read time. This is a diagnostic interval. It cannot prevent a player reading an intermediate EDID. It does not enforce a deadline on a player waking from standby.

The observer can examine all four sockets. Only the [bounded experiment](src/device/standalone/exercise.rs) is allowed to write in this new path. Its independent guard captures the original profile and recognizes the two exact predicted results. It handles controller loss, timeouts and normal release locally. A different profile, replacement receiver or restarted LG service can make restoration unsafe. The guard then refuses the write. A power failure or hung OS is outside this test.

## Deriving a profile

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

A route-specific change before publication is worth investigating because it could prevent even a brief HD offer on ARC or Optical. It needs a reliable output decision at both generation paths. A shared constant cannot express those rules. The live trial used EIM and did not edit a running LG process.

## Playback prerequisite

The [configuration service and mount investigation](CONFIGURATION.md) covers the factory cache, failed saves and the limits of a RAM-backed overlay. The C5 tests used only disposable files in a private mount namespace.

A prior per-input test delivered both formats to the C5 while its decoder remained stopped on the stock `TrueHD` model. The factory setting that enabled admission in the earlier lab sessions writes flash. In the saved configuration service the `setConfigs` rebuild merges volatile data and then factory data. The existing factory entry for `tv.model.edidType` is a likely reason the earlier volatile request left the effective model at `TrueHD`. That diagnosis is consistent with the readbacks. This experiment made no model request that changes a value.

Keep the independent recovery process while investigating admission. Before enabling unattended playback, verify that a RAM-only method can start the decoder, that each relevant service sees the same capabilities before a source reads them, and that the original state returns after disconnection or a failed operation.

## C5 results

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
