# Endurance testing on the running C5

This test answers two questions. Can the Rust supervisor recover an already rejected DTS stream and continue to supervise it? Can the same driver then handle a normal change to DTS-HD MA without another recovery?

## Session boundaries

The test harness selects one measured HDMI source and a known eARC receiver configuration. It starts the Rust supervisor in RAM, with standard input closed. Only the setup and cleanup paths own a temporary change to the **flash-backed** `tv.model.edidType` and the selected input's EDID. The setup uses LG's API to change `TrueHD` to `TrueHD+dts` and supplies the measured audio capabilities on the test socket. It leaves the other three input profiles alone. No boot job is installed.

1. **Start with a real rejection.** The source opens DTS core while the module is absent. The [late-loading code](DECODER-RETRY.md#standalone-recovery-on-a-running-tv) verifies LG's failure and the active input, then brings up the driver.
2. **Keep the active driver.** The [resident engine](src/device/live.rs) opens its policy session and starts the fast counter sampler before the first audio retry. The retry and the subsequent monitor share the driver owner, recovery guards and sampler. The first timer starts after confirmed eARC passthrough.
3. **Switch formats.** After 1,200 seconds of verified core playback, the source closes the track, sends short PCM and opens DTS-HD MA. The TV must produce a new matching output callback. The second timer requires a stable, unmuted decoder and 192 kHz transport. The monitor issues no second retry and never asks the player to restart.
4. **Restore stock.** After another 1,200 seconds of verified playback, the source returns to PCM. The driver owner checks for a quiet release and verifies unload. The settings guard restores the original model and input profile. The final check requires normal HDMI 1 PCM, the original four EDIDs, database hashes and configuration cache.

The [endurance monitor](src/device/driver/late/local/endurance.rs) derives the port and decoder slot from the active session. The measured source selection and the order of the two tracks belong to this test. The session does not persist across boots.

## How time and failures are counted

| Check | Acceptance condition |
|---|---|
| Playback clock | Each interval has its own TV monotonic start. Setup, acquisition, transition and teardown earn no credit. A gap over 3.5 seconds or a backwards clock fails the interval. |
| Active audio | One unmuted decoder on the selected input, correct carrier, same driver owner, unchanged EDID and active eARC passthrough. |
| Output continuity | The underflow count must stay constant **within** each interval. Accumulated counts during startup or the intentional transition are recorded separately. |
| HDMI activity | Audio and AVI InfoFrame counters must advance. A format, clock, mute or PLL generation change ends the interval. InfoFrames indicate metadata activity. The source independently checks ALSA progress. |
| Driver scope | The fast sampler checks ownership, probe state and counter limits. The slower playback loop additionally checks for a changed start count, match, status acceptance, mute fix or HD label fix. |
| TV health | Recheck the model, services, receiver, route, DSP and kernel messages at regular intervals. Retain the resource readings for the supervisor process. |
| Source | Confirm a non-audio HDMI carrier, the hardware sample pointer and payload progress. Verify the DTS core and lossless extension before transmission. |

The driver guard has a 21-second heartbeat deadline and a 2,550-second hard limit. The settings guard has a 68-second heartbeat deadline and a 2,700-second hard limit. Heartbeats cannot extend either hard limit. These limits bound this lab session. They do not configure a timeout for everyday playback.

The black test surface is rendered full screen on the source. The source checks all RGB bytes again after HDMI renegotiation and periodically throughout the run. TV-generated banners are outside this check. Both 5.1 tracks carry alternating rising and falling chirps in the center channel. The verified peak is −21 dBFS. The HD sample includes the MA extension and a separately decoded core. The repeated short extracts exercise continuous transport and format handling. They do not test full-length movie variation, receiver loudness or acoustic sync.

## Hardware results on firmware 33.31.69

**Both 20-minute playback intervals passed under one driver owner.** The automatic final PCM assertion failed while the original HDMI source was asleep. The subsequent full readback passed after the source woke. No repeat driver load, TV restart or profile repair was required.

| C5 observation | DTS core | DTS-HD MA |
|---|---:|---:|
| Verified playback | 1200.195 s | 1200.319 s |
| eARC carrier | 48 kHz | 192 kHz |
| Timed stream samples | 3,292 | 3,292 |
| Maximum interval between those samples | 1.025 s | 1.012 s |
| Underflow counter, start → end | 10240 → 10240 | 10670 → 10670 |
| Source clock observations | 1,616 | 1,605 |
| Approximate CPU use of the supervisor process | 4.82% of one core | 4.84% of one core |

The counter rose by 430 between the two timed intervals, which included closing one carrier, a PCM interval and opening the next. It never increased during either measured stream. The source intentionally inserted a short silent gap. This test provides no evidence of gapless switching.

The controller took 88,140 fast counter samples during the session. Its sampled resident memory ranged from 916 to 948 KiB. The process high-water reading was 6,320 KiB. CPU use comes from the change in the controller's own user and system ticks at 100 ticks per second. It includes test instrumentation and excludes helper processes, the two watchdog processes and independent DSP work. The sample range cannot rule out a slower leak.

### What happened at each start

* **Core.** The source was sending DTS before insertion. The HDMI service rejected it. The supervisor selected the codec, started the existing decoder and reapplied the unchanged eARC output once. The C5 acknowledged output 9.081 seconds after the rejection, including the checks and delays. The fast sampler was running before the first mixer request.
* **MA.** The same driver remained loaded through the PCM interval. The first observation of DTS-HD preceded the matched eARC callback by 1.602 seconds. The source verified a compressed stream with the MA extension. The C5 identifies the transport as DTS-HD. No second recovery, player restart within the track or service restart occurred.
* **Timing.** The first value starts at an explicit rejection, the second at a sampled HDMI format. The source, carrier, transport changes and startup paths affect the timings. Neither establishes acoustic onset at the receiver.

### Display and cleanup

The initial display rehearsal succeeded. A first launch stopped before the first audio interval because the source temporarily removed the display during EDID negotiation. The display monitor now waits for the new HDMI identity and verifies a black frame before enabling playback. The completed run recorded 51 all-black checks of the 3840 × 2160 surface and 3,379 display observations. The source verified both tracks and its hardware playback clock, then closed its audio endpoint and returned to the stock EDID.

The controller recorded both completed intervals, a successful local session, restored driver state and unload. Its final process exit was **1** with `no stable PCM`. The return input was connected but sending no audio. The source explicitly reported sleep. The original configuration hashes were already back and all three Rust processes had exited. Waking that source and generating a menu sound restored 48 kHz PCM. The separate check confirmed an active unmuted decoder, the original `TrueHD` setting, all four EDIDs, both configuration database hashes, the EDID cache and the original service identities. The six monitored services had zero restarts, the DSP reset count was zero and the temporary directory was gone.

The ARM build passed nine targeted tests under emulation. All 118 native unit tests passed. Native and emulated ARM matched 2,249 replies for 19 recordings and rejected the 34 injected faults. The C5 reproduced the 2,249 replies. The implementation under test is [a31b792](https://github.com/mihir-io/LG-C5-DTS-Passthrough/commit/a31b792b437eb491053bf9a53bc488238258e289).

This was a 40-minute transport test on a running set. It leaves extended movie playback, automatic cold startup and resume for later testing.
