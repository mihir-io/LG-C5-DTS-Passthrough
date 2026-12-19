# Recovering an HDMI stream that arrived before the DTS driver

LG C5 · webOS 25 · firmware 33.31.69 · 19 December 2026

**The saved C5 kernel can start a previously rejected DTS or DTS-HD stream on the existing audio decoder connection.** The tested order was to select the codec again, start the decoder, then let the output route run with the decoder active. No HDMI service restart, new EDID, input reconnection or video operation was part of this replay. The output route was a separate input to the experiment. Whether LG initiates that last step automatically on the TV remains open.

The TV inspection was read-only. The analysis used the installed ARM32 HDMI components, the saved ARM64 kernel and the [resident audio rules](../resident/README.md). No trial loaded a driver during live DTS playback. The source, DSP, mixer connections, callback delivery and time ordering were simulated. No automatic retry is enabled in the supervisor.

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
* The decoder's internal polling state can still reach 3 on the failed HDMI path. While the element remains open, its thread can continue reading the slot's information. LG has paths to notify the service and the audio sink of changed information. Whether those notifications restore bypass after a late start requires hardware evidence.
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

## Next hardware experiment

1. Use an already authorized DTS-capable model, a known eARC receiver and a continuous silent test stream with independent evidence the source is still sending packets. Establish the same open, stopped decoder and a fresh rejection before activation. The [idle startup trial](IDLE-STARTUP.md) did not exercise these conditions.
2. Leave the source and video untouched. After the driver self-tests, recheck input, session ownership, output, receiver capabilities and the decoder. If LG has already recovered, skip the retry. Abort on an ambiguous slot, stale signal, a concurrent change or an unsupported route.
3. Prefer a verified request through LG's audio controller. No safe external entry point has been demonstrated. A lower-level experiment would need a separate guard for ownership, races, mute and rollback. A pair of mixer writes cannot maintain LG's service state on its own.
4. Observe whether LG reselects the output on its own before evaluating a separate audio route request. Confirm the same decoder, correct input properties, advancing DSP counters, matched bypass, fresh matching output status and expected mute state. Check return to PCM on a normal stream stop.
5. Limit recovery to a single attempt for the interrupted startup stream. Leave subsequent codec changes to LG. Do not introduce a periodic restart, toggle the EDID or force unmute.

This investigation covers eARC. The resident driver and supervisor retain their existing [ARC and Optical limits](../resident/README.md). An audio retry cannot resolve a source that read a stale EDID and never sent DTS.
