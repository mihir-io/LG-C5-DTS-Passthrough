# Idle audio initialization on the C5

LG C5, software 33.31.69 · 19 December 2026

**The existing C module initialized and unloaded with no incoming audio on a fully booted TV.** The HDMI services were already running, the audio objects existed, and eARC was connected. This is a narrower result than initialization before the first stream on a cold boot.

## Live experiment

The [idle test](src/device/driver/idle.rs) uses the existing pinned C module and the supervisor's normal compatibility, diagnostic, self-test, ownership and release checks. The [PCM controller](src/device/driver.rs) still requires stable PCM during the ordinary playback trials. The new test never requests a model change or publishes an EDID.

1. Pausing the source left a valid 48 kHz PCM carrier and a running decoder for 12 seconds. The test correctly declined to load the driver.
2. The test controller selected an empty HDMI input and checked the cable state. The C5 reported `HDMIConnected=1` even without a cable. It also reported `AudioData=0`, `NO_AUDIO`, zero sampling rate, zero N and CTS, and two stopped, muted decoders. One decoder still had the previous PCM label. These observations distinguish a silent stream, a stale label and a genuinely idle input.
3. The selected input used LG's existing Auto setting. The original input used Pass Through. The idle controller recognized the actual input's audio template and verified an active eARC connection with zero program channels. No sound settings were changed.
4. The self-releasing diagnostic independently reported both decoder start flags clear, both renderers present, the audio output connected and its clock ready. The internal output still had a 48 kHz configuration even though the HDMI input had no clock.
5. The independent Rust guard loaded the same active driver used in the playback trials. Both driver self-tests passed. Six observations over 907 ms found no new decoder start, format override, accepted DTS event or mute correction. The guard restored the original state, verified removal and confirmed the idle state again. The experiment does not send a DTS sample.
6. The controller returned to HDMI 1 and resumed the original player. The TV reported a running, unmuted stereo PCM decoder at 48 kHz and eARC output. The six monitored services kept the same process identities. There was no DSP reset or change to the kernel taint value.

The reported underflow count was 175 before the final input change, 255 before the diagnostic, 255 throughout the driver test and 262 back on HDMI 1. The count also increased during earlier stock input switches. The result establishes a stable counter during the idle test only.

The two configuration databases and the on-disk EDID cache retained their original hashes. Selecting the previously unused fourth input with stock software added an LG control row and changed its live EDID before the successful driver test. Its new audio block matched the receiver's normal template for that port. All four EDIDs matched across the actual module test. The temporary driver and RAM files were removed. The original model remained `TrueHD`.

## Timing

| Observation from this run | Measured interval |
|---|---:|
| Guard preparation and diagnostic | 1,394 ms |
| Active insertion and confirmation by the supervisor | 143 ms |
| Kernel layout report to active message within that insertion | 47 ms |
| Six idle observations | 907 ms |
| Total test inside the Rust controller | 4,129 ms |

The kernel interval starts after some loading work has already happened. The controller times include validation overhead. None of these measurements is a boot-time bound.

## How the startup design would differ

The live experiment needs operational HDMI and receiver services. Ordering the full controller ahead of them creates a cycle. The C5's systemd 250.5+ verifier and a separate Linux builder both rejected a model with that dependency. Both accepted a model with independent preparation followed by a later supervisor. These were inert dependency models. No service was registered with the running system manager.

| Proposed stage | Responsibilities | Checks to defer |
|---|---|---|
| Early preparation in the Rust executable | Confirm firmware compatibility and DSP readiness after restore. Verify the audio objects needed by the C module. Prepare the module only if it can be done safely within a bounded time. | HDMI service replies, active source state, receiver policy and EDID changes |
| Regular operation in the same executable | Confirm module ownership, resolve the effective model and active output, evaluate receiver capabilities, manage source offers and handle recovery. | No dependency on an existing PCM stream for first use |

Normal LG startup must be able to continue if DTS preparation fails. The recorded boot gave only 26.5 ms from the normal service target to external input integration. Even the 47 ms kernel interval measured on the running TV exceeds that gap. An ordered job would need to be included in the relevant boot transaction, with completion defined by actual readiness. See [systemd 250 unit ordering](https://www.freedesktop.org/software/systemd/man/250/systemd.unit.html) and [service types](https://www.freedesktop.org/software/systemd/man/250/systemd.service.html).

No early installation path has been verified on this firmware. Snapshot restoration can preserve early service state. An HDMI application was already preloaded in the snapshot, and valid EDID bytes were present by the first recorded manager checks. Service ordering alone cannot guarantee that hardware has never exposed a previous profile.

**Source behavior matters.** A later EDID refresh can interrupt the link. A source may keep playing its current track until the player reopens it. Avoid unnecessary refreshes, verify both the actual offer and incoming codec, and treat a previously rejected decoder request separately from a source that is still sending PCM. The preferred outcome is a correct first offer before the source chooses its audio format.

The [decoder retry investigation](DECODER-RETRY.md) follows a stream that arrived too early. The offline C5 replay distinguishes starting an already connected decoder from restoring its compressed output route.

## Reproduction limits

The lab checks pin a particular firmware, receiver setup, source and empty input. These conditions describe the experiment. The empty-input Auto case cannot authorize DTS playback. This work did not demonstrate an early boot, initialization with no output objects, a first EDID guarantee, or continuity across a live capability change. The build passed 105 Rust tests, 19 recording comparisons with 2,249 matching decisions on the builder, ARM emulator and TV, and 34 injected fault cases on the two offline builds.
