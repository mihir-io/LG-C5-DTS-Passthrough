# C5 validation notes

The test C5 runs a 32-bit ARM userspace with kernel `5.4.268-329.ptl4tv.5`. HDMI 1 carries an Onn playing NHK World. The Fedora HDMI 3 output supplies silent, verified DTS core and DTS-HD MA samples. HDMI 2 connects to a Yamaha RX-V571 for ARC or through a powered OREI HDR-927U for eARC.

## What the recordings cover

The workstation replays 19 cases derived from earlier Python sessions. They cover four ARC sequences, five eARC health and settings sequences, four rapid returns, three mixed or longer sequences and three EDID or reconnection histories. Some exercise different parts of the same capture. The translator aligns decoder observations with the closest clock sample and supplies the known route where a historical event only recorded the EDID.

The verifier checks the expected actions, output formats, update counts and terminal release. Linux, emulated ARM and the C5 produced the same 2,249 replies. The decision digest also matches the earlier Rust policy running with the Python adapter. Linux and emulated ARM rejected 34 injected faults at the offending observation. Playback timing and recovery after a physical disconnect still require hardware tests.

## Native C5 experiments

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

The final native build passed 23 unit tests and Clippy with warnings denied. The recorded decisions have SHA-256 `68d739b73e753669c2bcef9f93b8abc0805d579b2eeeb8a12948d47f12d5abca`. Another 445 decisions from three direct ARC recordings matched between Linux and emulated ARM. These are additional replays of the hybrid sessions below.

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

The initial DTS probe stopped on an unresolved HDMI label before the decoder started. The monitor now tolerates a short interval for the idle decoder to acquire a format. A label with no clock or a muted decoder never qualifies as output. The follow-up captured the blocked route.

In offline replay, the C5's optical mixer selected the 0x02 mask. The firmware identifies the optical transmitter as output 2. In both decoder slots the original policy left the compressed path disconnected. Applying the [test policy](../optical/README.md) connected the renderer and mixer and accepted a simulated output event 5. The stock and modified C builds use the same imports and module ABI. The local rebuild of the unmodified driver matched all sections of the reference module except the .comment section containing the compiler version string.

## Limits

These are short supervised experiments. The hybrid tests document earlier behavior. The native tests only cover the cases identified above. The full physical cable, Bluetooth and display-mode matrix has not been repeated with every Rust revision. The extended listening and soak test remains deferred. Recordings, workstation tools and private device inputs remain on the development machine.
