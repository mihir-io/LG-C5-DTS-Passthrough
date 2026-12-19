# First DTS playback on a running C5

LG C5, software 33.31.69 · 19 December 2026

The [Rust listener](src/device/driver/late/local/first.rs) waits in userspace for the first failed HDMI DTS request. Ordinary PCM and Dolby playback leave the driver unloaded. A successful recovery hands the driver to the resident engine. Changing between DTS and DTS-HD MA then uses the same driver instance.

## Two ways to start

| Policy | Before DTS arrives | If LG has already rejected a stream |
|---|---|---|
| Load at power-on | Check that LG's audio objects and the receiver are ready. The [idle trial](IDLE-STARTUP.md) exercised initialization on an already running TV. | A new process can use the [late worker](DECODER-RETRY.md) to prove the most recent rejection. |
| Load on first DTS playback | Keep the listener active for the selected HDMI session. Do not insert the module on PCM, Dolby, silence or a codec label without a valid clock. | Use the same recovery path after identifying a new failed start. A launcher arriving late must check for an existing rejection before arming for future events. |

The trial selects the entry point at invocation. There is no installed boot job, app preference, USB recovery requirement or modification to webOS startup. Both policies depend on the source having seen an appropriate EDID. A receiver or player sending PCM cannot be made to send DTS by retrying a TV decoder.

## Evidence and ownership

1. The input sampler reads the HDMI audio status about every 100 ms. In the absence of a matching format, it avoids reading the kernel log and decoder graph. It also checks the session approximately every four seconds. The listener accepts a cancellation callback. Only the lab wrapper imposes an overall source deadline.
2. A live 48 kHz DTS or 192 kHz DTS-HD input is a hint. The [evidence checks](src/device/driver/late/local/evidence.rs) require a unique stopped, muted decoder, the matching HDMI socket and live eARC route, and LG's unsupported-codec and failed-start reports from the same service and task within 150 ms. The failure must be less than 14 seconds old at detection.
3. The log search moves with the clock and uses at most 18 seconds of history when identifying a new candidate. A newer session or signal boundary takes priority. Missing log coverage, a later LG decoder operation or another task breaks the proof. Once a candidate is accepted, the worker keeps its original evidence boundary and verifies that same event again.
4. The controller measures advancing audio and video packet counters with a stable clock. A separate owner rechecks the stream, audits the pinned image and requires a matching identity before inserting it. The owner and configuration guard have independent deadlines. A changed session requires a new assessment. The listener never loops over failed mixer writes.
5. The [decoder retry](src/device/driver/late.rs) proceeds after the driver reports successful self-tests and registrations. Two readings at least 150 ms apart can identify the known muted PCM fallback after Start. Otherwise the original 1.25-second observation window applies. Each mixer operation still requires new evidence. An accepted or already matched output precludes another output request.
6. The resident engine verifies the output callback, decoder, underflow count and transport on each format. The lab stops playback and confirms idle before releasing the driver. Only the temporary setup changes LG's flash-backed model value and the selected input's EDID. Cleanup verifies the previous model, both database hashes, all four profiles, the cache and service identities.

## Where the time went

The older resident runs took 8.86–9.12 seconds between LG's failed Start and a matching eARC callback. Recognition usually took about a tenth of a second. A faster poll alone would have made little difference.

* The listener now uses a measured packet interval in place of the extra 620 ms pause. It acts in the current process. A second independent process still owns the driver.
* A validated owner acknowledgment replaces the extra 810 ms pause after insertion. The output refresh can proceed early only after two consistent fallback readings and the ordinary action checks. The initial version measured 6.04 seconds for core and 6.35 seconds for MA.
* Each [read-only observation](src/device/standalone.rs) now checks both the session identity and the current receiver capabilities from the same readings. It compares all four current EDID digests, the selected input, the receiver details, the menu, the model and service identities. It reads the foreground, cable states, settings and owner at both ends of the observation. Each request gets a new observation.
* Those reads take place between the two HDMI packet samples. A short query waits out the remainder of the 122 ms observation period. After a slow query the controller collects a new pair. The evidence rules still reject a gap over 500 ms, stalled counters, relock or a changed stream.
* A single system service query reads all three unit identities, process IDs and activation times. The parser rejects duplicate, missing, unexpected or inactive units. This check is also used when initializing without a stream.

The independent owner still reconstructs the rejection, checks the image, runs the diagnostic and validates the driver registrations. Neither the post-start observation nor the quiet release period is included in the startup measurement. Shortening either would reduce test duration without moving first output earlier.

## Matched source tests

The `--c5-first-stream` trial uses a guarded HDMI 3 fixture on the measured firmware. Its source control and test deadline are separate from the listener. The listener and evidence checks use the active socket. The experiment used the same two silent clips in both orders. The source verified the non-audio carrier, the lossless extension in the MA bursts and continuing hardware playback. The TV made the recovery decisions with standard input closed.

| Event on the TV | Core first | MA first |
|---|---:|---:|
| Listener armed to LG rejection, including deliberate ordinary playback | 6.43 s | 59.60 s |
| Rejection to candidate identification | 91 ms | 113 ms |
| Rejection to validated driver ready | 2.80 s | 2.91 s |
| Rejection to confirmed eARC output | **4.22 s** | **4.49 s** |
| First sampled HDMI input to confirmed output | 4.25 s | 4.51 s |
| Next stream after PCM, same driver | MA in 1.68 s | Core in 1.53 s |

The final row starts at the first sampled HDMI input, since LG accepted those streams without a rejection. Each lock was followed by about 6.31 seconds of verified playback, advancing packet counters and no additional underflow during the measured stable interval. The two orders used different driver instances. Each order retained one instance across both formats. No HDMI service restart, player restart or EDID refresh was required to recover the rejected stream. The up-front test EDID publication happened before source playback.

There was one timed first start per format on the final build. The readings describe this TV. They establish neither a latency bound nor audible onset. A separate preliminary source run stopped early when one sampled userspace write count held still even though the hardware pointer advanced. The owner declined the changed transport and the configuration guard restored the original state. The corrected source monitor checks the hardware pointer on every report and allows up to 1.2 seconds for buffered writes to advance.

## When a process starts after playback

A separate trial launched a new `--c5-rejoin-once` process after the same MA source's rejected request. It reconstructed the stream identity independently. The test wrapper could veto a mismatch and could not authorize the retry. Output was confirmed 4.78 seconds after rejection, including 0.19 seconds before the process started. From process entry to the callback took **4.59 seconds**. The audio engine saw one accepted status and uninterrupted output during its subsequent six-second observation.

This exercises the missed-request branch of a possible power-on policy on an already running TV. If the driver is ready before playback, no rejection or mixer retry is needed. The second-format measurements indicate how that path can behave once the system is ready. They exclude webOS initialization, EDID negotiation and application startup. The TV was never rebooted for this comparison.

## Compiler comparison

The builder used the locked dependencies, Rust 1.100.1 and the existing ARMv7 musl target with one code generation unit, stripped executables, abort on panic and overflow checks enabled. Each variant reproduced the recorded 2,249 decisions and 34 injected fault results in ARM emulation. Only the original release build ran the live audio trials.

| Optimization | Link-time optimization | Bytes | Median replay | Median read-only inspection |
|---|---|---:|---:|---:|
| `s` | Thin | 1,420,380 | 66.25 ms | 305 ms |
| `2` | Thin | 1,646,020 | 62.50 ms | 320 ms |
| `3` | Thin | 1,744,612 | 62.50 ms | 315 ms |
| `3` | Full | 1,682,908 | 62.50 ms | 315 ms |

For each executable the TV ran one warm-up and eight measured groups in balanced order. Each group timed four separate replays and one read-only inspection in RAM. The replay figure divides the group time by four. The TV clock had 10 ms resolution. The output digest from the final replay in each group matched the reference. All inspections returned matching service identities, settings and stock profiles. Timing ranges overlapped. Keep the size-oriented release profile. A few milliseconds per full trace offer little evidence of an improvement to stream onset.

## Validation and cleanup

The final build passed Clippy with warnings denied, 126 native tests and 104 device tests under ARM emulation. Native and ARM builds agreed on 19 recordings and 2,249 decisions and stopped on all 34 injected failures. The TV replay matched. A separate final read confirmed `TrueHD`, both database hashes, the cache, all four stock profiles, unchanged service generations, zero DSP resets, Quick Start+ off, and no test worker, module or staging directory. No launcher was installed.

## What changed on a fresh boot

HDMI 3 initially had a reduced stock profile. Selecting it with stock software restored the ordinary multichannel profile. The first two attempts to enable the temporary model stopped before any module insertion. An additional diagnostic showed LG itself regenerated the unselected, disconnected HDMI 4 profile during the model change. The receiver and the three other EDIDs were unchanged.

Rebuilding the 256-byte stock EDID offline by inserting `3d 1e c0` and `5f 7e 07` immediately before the MAT descriptor, updating the CTA lengths and correcting the checksum reproduced the observed image exactly. The [fixture](src/device/driver/late/local.rs) predicts the bytes from the current input, requires the measured original and resulting digests and verifies the fourth socket is disconnected. It never publishes to HDMI 4. Rollback still requires the complete original profile. A connected fourth source remains untested.
