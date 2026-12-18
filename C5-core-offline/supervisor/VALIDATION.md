# C5 supervisor validation

The test TV is the 32-bit ARM userspace LG C5 with the 5.4.268-329.ptl4tv.5 kernel. The source for live ARC tests was the direct Fedora output on HDMI 3. The Onn on HDMI 1 ran NHK World between tests. The receiver was connected directly to HDMI 2 for regular ARC.

## Rust build

The Linux builder produced a static armv7-unknown-linux-musleabihf release executable. The final build uses a bounded message reader and forbids unsafe code in the crate. It passed Clippy with warnings denied, seven unit tests, the QEMU partial-message timeout check, 19 recording-based cases with 2,249 decisions, and 34 failure injections. Native Linux, QEMU ARM and the C5 in memory produced the same SHA-256 for the recorded decisions. The fault cases ran on Linux and QEMU. The C5 replay included a separate live IPC open and close.

The replay cases include four ARC sessions, five eARC health and settings sequences, four eARC rapid returns, three long or mixed eARC sequences, and three EDID and reconnection histories. Several cases exercise different aspects of the same session. The translator reconstructs missing route metadata for the historical profile-only events. These cases do not count as additional physical reconnections.

## Live ARC results

Elapsed time runs from the return request to the C5's fresh encoded audio callback. The settings cases include source reacquisition and reopening the Fedora player. All cases use silent audio. There is no independent receiver-display or listening verdict.

| Transition | Earlier Python | Rust | Recording |
|---|---:|---:|---|
| HDMI 3 → 1 → 3 | 0.496 s | 0.397 s | rust-switch01 |
| Pass Through → Auto → Pass Through | 7.766 s | 7.708 s | rust-auto01 |
| ARC → TV Speaker → ARC | 8.114 s | 8.191 s | rust-speaker03 |

The same source and driver continued through the input switch. For both sound menu changes LG republished HDMI 3 and one repair was authorized before source restart. The timing differences are small and mixed. They cannot establish a speed advantage for either language.

The first two tests used the initial ARM build. The last used the version with safe Rust input handling. All three live recordings passed the final ARM build under QEMU. The independent verifier checked the TV's PCM return, service identities, original model, database hashes, HDMI ports, source readbacks, driver removal, RAM cleanup and moving NHK video.

The first Speaker run recovered DTS but left the previous HDMI 3 proposal in one LG control record after stock EDID bytes returned. A stock selection of HDMI 3 and return to HDMI 1 cleared it. The cleanup owner now recognizes that exact case and can perform the same refresh once. The condition and unrelated-state refusal were exercised offline in all four controller variants. A later attempt exceeded the existing ten-second setup deadline and ended before playback. The final Speaker run passed with no extra refresh required.

## Live eARC results with the OREI

The TV returned to the OREI on HDMI 2. I used the HDMI 3 Fedora source and compared the final state with a fresh eARC baseline. All encoded probes were silent. These results confirm TV output status and timing only.

| Session | Observed on the C5 |
|---|---|
| auto38 | Separate DTS core and DTS-HD MA runs, then 12 stable playback windows over 83 seconds with DTS-HD, DTS, TrueHD and PCM, including pauses and seeks. One driver instance. |
| auto40 | Rapid eARC Off → On with core. Two accepted 48 kHz callbacks. Physical activation followed the provisional event by 409 ms. |
| auto43 | Rapid eARC Off → On with MA. Two accepted 192 kHz callbacks. Physical activation followed the provisional event by 181 ms. |

An early run used a stale Fedora ALSA index. The source is now identified by its PCI device and TV capabilities. Three guard stops exposed stale initial timing, a settings read spanning the lower time boundary and a pre-confirmation Off sample paired with a post-confirmation counter. The adapter now forwards refreshed observations, checks both ends of the sample and hands back a fresh On reading. The rapid return checks passed without relaxing the timing limits. A transient receiver status during an earlier rollback required a stock input cycle to clear one delayed service record. The final MA run restored the original model and database, driver state, four HDMI port digests, LG service identities, output settings, both sources and moving NHK video. The extended playback soak remains deferred.

These runs used the Rust decision process and the previous Python adapters. Do not count them as live results for a later native device implementation.

## Reproduction

Run `python -B check_rust.py rust-switch01 rust-auto01 rust-speaker03` in the parent project to review the ARC records. Raw captures are under `build/regular-arc` and `build/advertise` in the local workspace. The build, replay, fault and device reports are under `build/rust`. The scripts depend on the existing local recordings and build toolchain. Do not copy the captured settings or temporary controller to another TV.
