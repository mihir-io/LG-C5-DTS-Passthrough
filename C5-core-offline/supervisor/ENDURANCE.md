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
