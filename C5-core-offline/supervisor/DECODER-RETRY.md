# Recovering an HDMI stream that arrived before the DTS driver

LG C5 · webOS 25 · firmware 33.31.69 · 19 December 2026

**The running C5 recovered both DTS core and DTS-HD MA on eARC after it had rejected the first decoder request.** Each stream kept running on the same HDMI input. Loading the driver left the decoder stopped. Selecting the codec again and starting the decoder left the output on PCM. A single reapplication of the existing eARC output selection completed each recovery. The HDMI service kept the same process and activation time.

The original analysis used the installed ARM32 HDMI components, the saved ARM64 kernel and the [resident audio rules](../resident/README.md). The replay modeled the source, DSP, mixer connections, callback delivery and timing. The separate [hardware trial](#hardware-trial) tested the resulting prediction with real HDMI input. The initial trials used silent samples. A later [audible repeat](#audible-repeat) confirmed sound for both formats. This experiment is isolated from ordinary supervision. No automatic retry or boot job is enabled.

## Which failure are we recovering?

| Observation | Interpretation | Action |
|---|---|---|
| The source is transmitting PCM or Dolby | The source already chose that format | Leave the decoder alone. A decoder retry cannot make the source transmit DTS. |
| HDMI has DTS, but the HDMI service disallows it | On the captured firmware, the effective `TrueHD` model directs LG to stop audio decoding | Resolve the [effective model](CONFIGURATION.md) first. Advertising DTS alone is insufficient. |
| HDMI has DTS, LG requested it and the kernel refused it | The target for this investigation | After driver readiness, check whether LG already recovered. Consider one retry for the same live stream and decoder. |
| The decoder runs, but the route or output is wrong | Starting it again risks disrupting a working input | Check output selection, routing, mute and data flow separately. |

In an earlier stock-driver capture the C5 saw DTS core at 48 kHz. LG requested decoder codec 48 and then Start. Both failed. The same slot stayed stopped and muted for eight samples. A later loss and return of the HDMI audio signal triggered another attempt. The HDMI format label also outlasted the source payload, so a label alone cannot establish that a stream is live.

## What LG does

```mermaid
flowchart TD
    A[HDMI audio format event] --> B{LG watcher permits DTS and sees a change?}
    B -->|No| C[Stop audio or keep the cached selection]
    B -->|Yes| D[HDMI controller changeCodec]
    D --> E[Stop the decoder element if LG considers it started]
    E --> F[Set start information for the same decoder]
    F --> G[Select codec then start decoder]
    G --> H{Kernel accepted?}
    H -->|No| I[Decoder stopped with no selected codec]
    H -->|Yes| J[Read HDMI format and prepare the audio input]
    J -. Check for an asynchronous route update .-> K[Output selection with the decoder running]
    K --> L[Verify matching bypass, data flow and output event]
```

The HDMI audio element's `AhdmiCore::updateInputType` emits `changeCodec`. The watcher can discard duplicate notifications and keep its previous choice. The controller registers that action against `HdmiController::setAudioCodec`. Its ordinary DTS branch targets `audio-decoder` and calls `doStop`, supplies the codec via `setStartInfo`, then calls `doStart`. The examined branch has no video restart. A separate `startAudioDecoding` action omits the stop.

LG uses different numbering at each layer. These values describe the two cases tested here.

| Format | HDMI watcher | Decoder request | HDMI input to DSP, codec and mode | eARC status event |
|---|---|---|---|---|
| DTS core | 48 | 48 | 5 and 1 | 5 |
| DTS-HD, including the MA test stream | 49 | 51 | 6 and 4 | 7 |

A failed start can leave the service and the driver with different views of the same decoder.

* In the unshared element path, `Element::Base::start` sets its status to `0x30` before calling the audio implementation. Success advances it to `0x31`. The error path can return with `0x30` still set. `ElementController::bStarted` treats both values as started. An ordinary second start can therefore be skipped.
* The decoder's internal polling state can still reach 3 on the failed HDMI path. While the element remains open, its thread can continue reading the slot's information. LG has paths to notify the service and the audio sink of changed information. Neither live run showed an automatic bypass match during the observation after Start.
* In the replay, the controller's stop step moved the element out of the started states even when the kernel reported that the decoder was already stopped. The codec-change branch continued to supply the codec and request start. This observation does not establish how the complete service handles an error or a simultaneous input change.

I found no decoder retry endpoint in the installed HDMI, audio or audio-output service declarations. The HDMI mute method handles mute ownership, the multi-audio method selects left/right output and the examined properties path goes to video diagnostics. The internal action name alone does not make it a callable webOS service method.

## Replay results

The fixture kept the same open decoder, input binding and HDMI signal through rejection and activation. It ran the stock admission path first, then enabled the module's modeled admission and routing decisions without clearing that state. For each format and both decoder slots, it varied the prior output flags and whether LG requested the PCM route before or after the rejection. The output request used the previously recorded eARC fallback values. Each row covers 16 cases.

| Sequence after activation | Decoder running | Compressed bypass selected |
|---|---:|---:|
| No action | 0 | 0 |
| Start only | 0 | 0 |
| Select codec only | 0 | 0 |
| Select codec, start | 16 | 0 |
| Reapply output, select codec, start | 16 | 0 |
| Select codec, start, reapply output | 16 | 16 |
| Stop, select codec, start, reapply output | 16 | 16 |

The 112 retries and eight fresh starts made 120 kernel cases. The successful sequences matched the fresh controls on the observed decoder, DSP configuration requests, mixer links and bypass. After a matching synthetic status event, the replay requested non-PCM output at 48 kHz for core or 192 kHz for HD. A separate replay used the kernel return values in 16 selections of LG's ARM32 controller and element branches. External calls and asynchronous work were represented by fixtures.

**A successful return code is weak evidence.** In 12 extra fault cases, the model failed one connection at the decoder, renderer or mixer. Selection, start and output controls still returned success with a missing link. The resident driver's HDMI policy can provisionally accept a format event before a route match. Neither that event alone nor a started flag demonstrates working audio. Prior live DTS runs also showed `CurCodec=UNKNOWN` while the driver and receiver were working.

## Hardware trial

The [Rust guard](src/device/driver/late.rs) runs only in an explicit laboratory mode on this C5. The same build passed 112 Rust tests and the C5 reproduced 2,249 reference decisions. A separate rehearsal exercised the model guard on stock settings before either stream. The [idle startup trial](IDLE-STARTUP.md) covered initialization with no audio.

### Isolate the missed decoder request

1. Begin on HDMI 1 with stock PCM. Record controller identity, audio configuration, receiver capabilities, HDMI profiles and database fingerprints. Arm an independent model guard. Select HDMI 3 once and establish a PCM control there. The physical input is specific to this fixture. The guard resolves the decoder slot from the input binding and verifies it independently through ALSA.
2. Set only `tv.model.edidType` to `TrueHD+dts` through LG for both runs together. Confirm the expected database change and unchanged input profiles. The selected HDMI profile still omitted DTS. The controlled source deliberately sent a verified silent bitstream anyway. This separates LG's permission to request DTS from the player's choice based on the EDID.
3. Start each encoded stream with the module absent. Require live HDMI audio and clock, the expected codec and carrier, a unique stopped and muted slot, a fresh rejection for that codec and a failed Start for that slot within 150 ms. In both trials LG used decoder 0. The other decoder stayed stopped.
4. Run the self-releasing diagnostic, verify the original state and confirm the same source is advancing. Let an independent guard load the active driver in RAM. Observe for 810 ms before considering a retry. The controller checks the source again before each individual audio request. A stale receipt, existing route match, unexpected status, different slot or changed configuration prevents the corresponding write.
5. For the still-rejected stream, request the known codec and Start once. Wait 1.25 s. Only if there is one input start, no match, no accepted status and the exact known fallback selection, reapply the existing `Sndout EARC Outputtype` once. This asks the audio output path to evaluate the now-running decoder. It leaves the eARC support setting and Digital Sound Output menu untouched. The controller sends no explicit Stop or unmute.

### Observed sequence

| Evidence | DTS core | DTS-HD MA |
|---|---|---|
| Stock rejection and failed start | Codec 48, slot 0 | Codec 51, slot 0 |
| After loading the driver | Stopped, muted | Stopped, muted |
| After codec selection and Start | Running, muted, PCM, no bypass match | Running, muted, PCM, no bypass match |
| After reevaluating the output | One match, DSP bypass `dts`, status 5 | One match, DSP bypass `dts_hd_ma`, status 7 |
| C5 non-PCM eARC callback | 48 kHz, two carrier channels | 192 kHz, eight carrier channels |
| Rejection to output callback | 6.239 s | 6.448 s |
| Bypass match to output callback | 34.5 ms | 110.1 ms |
| Source blocks at six progress checks | 62, 104, 167, 188, 230, 314 | 35, 85, 137, 158, 212, 309 |
| Output underflow counter before refresh, first and last stable samples | 634 → 646 → 646 | 1198 → 1202 → 1202 |

Times use the C5 kernel log for one run per format. The long intervals include diagnostic insertion and removal, deliberate waits, readbacks and source acknowledgments. The shorter intervals measure only the last part of the audio path. Neither measures audible delay or predicts boot performance. Carrier channel counts describe transport framing. They do not reveal the speaker layout.

The C5 DSP first reported each codec on its main path. The bypass event appeared only after output reevaluation. In each run decoder 0 then reported running and unmuted, with `Pass-Through` on the return path. Underflows increased around the transition and stayed flat across eight checks spaced about 200 ms apart after a 950 ms settling interval. Both runs retained `CurCodec=UNKNOWN`. The source reported continuing writes and the same EDID in 19 samples per stream. The guard checked the codec-specific callback, route match, override and input start independently. There was no direct eARC capture, DSP byte count or listening test.

### Cleanup and visual impact

Only after verifying the output did the source switch to PCM. The TV reacquired PCM before each driver removal. A second guard restored `TrueHD` after the second run. Both configuration database hashes and the on-disk EDID cache matched their originals. HDMI 1 was selected again with 48 kHz PCM and an unmuted decoder. There was no DSP reset. The three guarded service identities stayed fixed and the six monitored services retained their PIDs with zero restarts.

LG presented its normal full stock HDMI 3 profile when that input was selected. The previous idle capture had a reduced profile on that port. The source independently read the full stock profile after cleanup. No custom EDID was published, no eARC toggle was issued and no startup files were installed. Only the temporary model change and its restoration requested writes to the configuration database. A power cut or frozen kernel could defeat the temporary rollback.

The input switches bracketed the experiment. Neither recovery requested a video change, HDMI renegotiation, service restart or source reopen. The source kernel log showed no display event in the test window. The C5 had a recurring HDMI receiver warning roughly every seven seconds that continued after cleanup. There was no correlated video reset in the retained log. The display was blanked and no frames were recorded, so a short flicker cannot be excluded.

### Moving picture repeat

**The viewer reported no flicker, blackout or pause during either recovery or driver removal.** This repeat used the same C5 driver, test guard and silent audio streams with the receiver muted. One continuous 48 fps H.264 video showed a moving sailboat, a sweeping marker and a frame number. Labels marked the two formats, driver load, decoder start, output reevaluation and unload. The observation excludes the deliberate HDMI input switches before and after the test.

An initial attempt stopped before decoder Start when two valid source samples reported the same completed write count. The guard removed the driver and restored `TrueHD`. The external controller now checks more often and waits for a strictly higher count within the original 1.2 s limit. A stalled or late response still fails. This changed no TV code.

| Completed repeat | DTS core | DTS-HD MA |
|---|---:|---:|
| Source frame at load cue | 771 | 1,503 |
| Source frame at output reevaluation cue | 1,017 | 1,665 |
| Source frame at unload cue | 1,179 | 1,838 |
| Rejection to C5 eARC callback, including test checks | 7.383 s | 5.741 s |
| Bypass match to C5 eARC callback | 34.7 ms | 107.0 ms |
| Confirmed non-PCM carrier | 48 kHz | 192 kHz |

The source painted all 2,219 decoded frames over 46.24 seconds. Cue numbers identify when a label appeared at the source. They are not synchronized measurements of the panel. The largest source frame interval after the first two frames was 34.6 ms during the HD unload. The observation supports visible continuity on this run. There was no capture of individual panel frames or audible recovery time.

The C5 reported DSP bypass for both formats. All four EDIDs, both database hashes and the saved EDID cache matched the start of this repeat. The driver was absent, `TrueHD` was restored and HDMI 1 carried unmuted 48 kHz PCM. The six monitored services retained their PIDs with zero restarts. The DSP reset counter remained zero.

### Audible repeat

**The listener heard both DTS core and DTS-HD MA after the driver loaded during ongoing playback.** The same guard ran on the C5. A continuous 48 fps video showed numbered rising and falling chirps every 256 ms. The counter used the HDMI source's hardware sample position, subtracting 384 ms of initial padding. The test signals peaked at −21 dBFS on the center channel. We checked the decoded HD stream, its embedded core, and the compressed payload of every burst in each repeating sequence.

| Measurement in this run | DTS core | DTS-HD MA |
|---|---:|---:|
| Rejection to eARC callback, including diagnostic waits | 6.912 s | 6.036 s |
| Bypass match to eARC callback | 34.9 ms | 107.8 ms |
| Source timer when the output request acknowledgment appeared | 7.19 s | 6.24 s |
| C5 non-PCM carrier | 48 kHz | 192 kHz |
| First audible tone, listener estimate | Heard, number unknown | Around 38 |

The HD counter displayed 38 from 9.51 to 9.78 s. The output acknowledgment appeared during tone 25. The C5 callback followed the bypass match by about 108 ms. Using the displayed acknowledgment as an approximate reference places the callback near 6.35 s on the source timer. The listener's estimate therefore suggests **roughly three more seconds before audible HD sound**. This figure includes uncertainty from the observation, the control path, video presentation and the output chain. There was no synchronized microphone or eARC capture. We cannot assign the wait to an individual device.

Time until the first audible sound and lip sync during sustained playback are different measurements. We made no new lip-sync measurement here. The experiment also does not predict a normal startup delay. It deliberately waits at several stages to separate the effects of loading, starting and routing.

The source rendered 2,519 frames and its hardware sample position advanced throughout both streams. Each run produced a single bypass match and matching accepted status. The original `TrueHD` model, both configuration database hashes, the saved EDID cache and all four input profiles were verified after cleanup. HDMI 1 resumed unmuted PCM. The module was absent, with zero DSP resets and zero restarts for the six monitored services.

## Standalone recovery on a running TV

The second experiment starts a fresh copy of the [Rust supervisor](src/device/driver/late/local.rs) **after LG has refused the stream**. Standard input is closed. The workstation starts playback, observes the source and stops it after the measurement. It cannot approve the next audio operation. No playback request, seek or track change is needed between the rejection and the recovered output.

| Component | Responsibility |
|---|---|
| Temporary test setup | Check the original configuration, arm a separate cleanup process, change the model through LG's API and publish a measured EDID on just the test input. Wait for the first failed request before starting the worker. |
| One-shot worker | Independently identify the live input, receiver, offer, slot, clock and failed LG request. Refuse an unexpected identity. Run at most one decoder retry. |
| Driver owner | Independently check the same failure and image. Audit, load and later release the driver. Enforce an expiry even if the worker disappears. |
| Cleanup process | Wait until the driver is absent. Restore only the recognized model and EDID changes. Verify the configuration databases, EDID cache, services and all input profiles. |

### What qualifies as a live rejection?

1. The foreground HDMI input is connected, carries the measured DTS offer, uses bitstream input and has a confirmed compatible eARC return route in Pass Through. The return port cannot serve as the source.
2. The hardware reports a live HDMI audio clock with DTS at 48 kHz or DTS-HD at 192 kHz. Exactly one connected decoder for that port is stopped, muted and unassigned. The other decoder is idle. A second mixer read checks ownership.
3. The current HDMI service logged an unsupported codec followed by a failed start on the same task for that slot within 150 ms. The worker admits a failure less than 14 seconds old at detection. Later LG decoder operations invalidate the pair. Missing log coverage also blocks recovery.
4. HDMI Audio and AVI InfoFrame counters must both advance. The worker checks the clock and watches for format changes, loss of clock, mute and PLL relock across the attempt. It repeats the checks before selection, start and any output reevaluation.

The [local evidence checks](src/device/driver/late/local/evidence.rs) establish current transport activity. InfoFrames alone cannot establish audio payload progress or prove what a receiver played. The independent source observations and the C5's output callback supply separate evidence. A successful trial requires the matched route, accepted status, running unmuted decoder and steady output without increasing underflow.

The measured setup has two selectable test sources. Only the fixture knows which input to use for each trial. The worker resolves the socket and decoder at runtime. It rejects ambiguous bindings. Tests exercise the four socket mappings offline.

### C5 measurements with the standalone worker

In the movie tests the player selected an English 5.1 DTS-HD MA track. The source reported one active DTS-HD output. Its playback state was already playing before the new worker started. Video presentation timestamps advanced after recovery. The TV independently observed the rejected request and the subsequent eARC callback.

| Observation | DTS core | DTS-HD MA, first movie run | DTS-HD MA, repeat |
|---|---:|---:|---:|
| Input and decoder slot | HDMI 3, slot 0 | HDMI 1, slot 1 | HDMI 1, slot 1 |
| LG rejection to fresh worker start | 0.854 s | 1.058 s | 1.054 s |
| Worker start to eARC callback | 8.778 s | 8.697 s | 8.847 s |
| LG rejection to eARC callback | 9.632 s | 9.756 s | 9.901 s |
| Output reevaluation acknowledgment to callback | 34 ms | 107 ms | 106 ms |
| Last steady sample after callback | 10.95 s | 10.86 s | 11.93 s |
| Accepted event and link rate | 5 at 48 kHz | 7 at 192 kHz | 7 at 192 kHz |

Times use the C5 clock. The 192 kHz value describes the carrier. The player reported a 48 kHz track. The timing includes repeated checks, a diagnostic module audit and deliberate waits. The callback indicates output readiness at the TV. The experiment did not measure acoustic onset, verify receiver lock by ear or prove lossless payload identity.

Every row of results used one decoder start, one bypass match and one accepted status. Selection and start alone left the output at PCM. Reapplying the unchanged eARC output selection once produced the expected event. No underflow increase occurred during the steady samples. No service restart, player restart, input switch or HDMI profile rewrite was needed **during recovery**.

### Cleanup observations

* An earlier core run exposed a race after the source stopped. LG stopped its decoder and started it again roughly 250 ms later. The module restored its original state and unloaded, but the overlapping event failed the strict removal check. The revised guard looks for 1.1 seconds of continuous idle or PCM, independently of the playback result. The repeat passed. The test fixture can return to the other idle input during cleanup if the source never settles.
* In the first movie run the player stopped and the TV restored the model and all profiles. The original final PCM check failed. A later read showed an idle PCM label at 768 kHz with an unknown decoder format. Moving the menu highlight yielded normal 48 kHz PCM. The repeat generated a menu sound **after** the source saw its stock EDID again. The final PCM and restoration checks passed.
* The final build passed 116 Rust unit tests and seven targeted ARM tests. Native and ARM playback decisions matched across 19 recordings and 2,249 replies. Both stopped on all 34 injected faults. The C5 reproduced the 2,249 reference replies. These regressions complement the new live trials.
* Both configuration database hashes, the EDID cache and all four EDID hashes returned to their starting values. The module and worker were gone. All six monitored services retained their original processes and the DSP reset count remained zero.

### Implications for startup

The one-shot mode addresses a stream already arriving as DTS. It runs on an already booted set. It is deliberately bounded and releases the module at the end of the lab window. Ordinary supervision has no automatic startup or repeated retry enabled. The worker still depends on a recent, recognizable LG failure and a verified receiver. The observations and writes cannot be made atomic with LG.

For an installation, keeping `tv.model.edidType=TrueHD+dts` while enabled could allow a source to select DTS before the driver is ready. An explicit disable should restore the owned value to its original `TrueHD`. A health failure should prevent repeated loads. This test used a guarded temporary change to the flash-backed value and a measured per-input EDID. It did not establish which EDID a cold or waking source reads first. A source already sending PCM or Dolby can continue sending it. Direct ARC and Optical late recovery remain untested. The existing [ARC and Optical limits](../resident/README.md) still apply.
