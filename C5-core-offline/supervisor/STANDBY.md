# Standby and wake on the C5

**Two different wake paths have been measured.** The original tests below kept the driver loaded. The later [automatic shutdown and wake trials](LAUNCHER.md#automatic-shutdown-and-wake) deliberately retired the driver and gave a new owner a chance to recover the continuing stream. The C5 confirmed core 6.655 s after Active and MA 6.296 s after Active in those trials. Both paths used LG Active Standby. A real kernel suspend and an overnight fresh boot have different recovery requirements.

This test asks whether an HDMI source that keeps transmitting can regain DTS over eARC after an ordinary standby cycle. The test starts with a verified output, lets LG handle the power transition and requires new output evidence after the TV begins waking. The supervisor and audio module run in RAM. There is no boot job.

## What counts as a pass

1. The lab checks the original model, HDMI input profiles, audio settings, receiver and PCM. The [late-loading fixture](DECODER-RETRY.md) selects HDMI 3, temporarily changes the flash-backed model setting from `TrueHD` to `TrueHD+dts` and publishes the test audio capabilities for the selected input.
2. The source sends a verified silent DTS core or lossless DTS-HD MA payload over a separate HDMI audio endpoint. Every MA burst contains both the extension and the lossless substream. A blank black picture covers the active source display. The player verifies the non-audio flag and hardware clock on the source. The TV must first recover a genuine failed start and produce the expected output callback.
3. The external controller requests normal standby with LG's power service. It sends a network wake packet to the TV after a fixed interval. The Rust worker can read the power state. It has no instruction to turn the TV off or on. Its [standby observer](src/device/driver/late/local/standby.rs) records the transition from `Active` through `Active Standby` and back to `Active`. A screen blank alone cannot pass.
4. The worker keeps the driver and settings guards alive. During the expected outage it checks the driver identity, registered hooks and activity limits without demanding continuous eARC or attempting a second decoder start. Only the standby guards use the monotonic clock for their deadlines so frozen CPU time does not consume a heartbeat. The observation also has a separate elapsed-time limit.
5. The observer identifies the active decoder from the live HDMI binding after wake. It requires the same module owner, a new start and bypass match, the correct new output callback, a running unmuted decoder, advancing HDMI audio and video counters, a stable output underflow count and the original eARC session. It checks the receiver and the complete input offers again.
6. The sender closes. The driver guard confirms quiet output before unloading. The model guard restores the original setting and input profile. A final check compares all four EDIDs, the configuration hashes and the HDMI cache, and verifies HDMI 1 PCM.

The test uses the actual LG state transitions and evidence from the running processes. A boot identifier alone is insufficient on this firmware. The same identifier has appeared after a full power loss.

## Reading the measurements

The output callback is the C5's report to its audio stack. Core uses output event 5 and a two-channel 48 kHz carrier. MA uses event 7 and an eight-channel 192 kHz carrier. These describe transport. They do not identify the number of channels in the soundtrack or measure when sound reaches a listener.

A negative offset means the callback arrived while LG was preparing to turn the screen back on, before the worker first observed a fully active state. The observer polls the power state, so offsets are approximate. They show the order of events. Lip sync needs a separate measurement.

## Cleanup timing

During the first longer MA test, the monitor verified playback after wake but the driver guard rejected the unload log. LG had issued two more PCM routing callbacks near the unload boundary. The kernel log independently confirmed restoration of the gate and removal of the driver. The model, PCM and four profiles also returned to their original state.

The revised standby test requires at least 2.1 seconds of unchanged idle state **and** driver counters. It checks both again after reading the foreground input. The unload check still requires the exact restoration and unload messages. If the child exits without acknowledging cleanup, the supervisor distinguishes that outcome from a timeout.

## Results on the C5

The times below are from the worker. Each row represents an independent standby cycle over eARC on firmware 33.31.69. The standby interval is the time between the observed standby and active states. The final column measures the verified output callback relative to the first observed active state.

| Quick Start+ | Signal | Standby | New eARC callback | Offset from Active |
| --- | --- | ---: | --- | ---: |
| Off | DTS core | 30.30 s | Event 5 | +0.41 s |
| Off | DTS-HD MA | 66.89 s | Event 7 | −3.36 s |
| On | DTS core | 30.46 s | Event 5 | −0.05 s |
| On | DTS-HD MA | 66.85 s | Event 7 | −3.36 s |

The longer repeat with Quick Start+ off and both runs with it on used the stricter cleanup check. The first core trial used the original check and passed it. Every row required one continuous source stream and the same supervisor process and driver instance across standby. LG started the decoder once more on wake. The test issued no decoder commands during that transition. The audio hardware and the original source clock were checked separately. The driver was removed between runs.

The kernel suspend counters stayed at zero, and the difference between elapsed and running time stayed within a millisecond. Both settings produced LG active standby during these windows. They do not establish what happens after a longer shutdown, system suspend, cold boot or mains loss. The short runs also cannot establish which Quick Start+ setting is faster. The source was silent and no acoustic measurements were made.

The final state was HDMI 1 PCM with the original `TrueHD` model, Quick Start+ off, the saved HDMI profiles restored and the test worker and driver absent. No startup item was installed.
