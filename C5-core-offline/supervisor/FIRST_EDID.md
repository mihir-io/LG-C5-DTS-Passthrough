# Selecting DTS before LG publishes an HDMI EDID

**Preferred point to test on the C5** — use the complete EDID that LG just assembled for one input, before its writer compares, caches or sends any bytes. At that point LG has already chosen the current video mode, physical address, speaker allocation and timing data. Rust can check the audio against the active output without predicting the rest of the display profile.

This is an offline result for firmware 33.31.69. Both replay commands read JSON on standard input. Neither connects to LG services, installs anything or controls the first EDID a real source sees. The [live experiments](STANDALONE.md) are unchanged.

## Where the decision fits

In the saved external input manager (EIM), ten direct HDMI sequences across two `interface_eim_updateEdid` overloads set properties, generate the EDID and call the writer in sequence. Configuration, game mode and sound setting callbacks feed this code. The status query reads information after generation. The call sites do not establish what happens first during cold boot.

```mermaid
flowchart TD
    P["Set properties for one input"] --> G["LG selects an audio block and speaker allocation"]
    G --> A["LG assembles the full EDID and checksums"]
    A --> H["Proposed Rust check on this image"]
    C["Current route, receiver limits and driver state"] --> H
    H -->|Validated image| W["LG compares a 512-byte buffer"]
    H -->|Insufficient evidence| D["No replacement from Rust"]
    W -->|Different| T["Request a driver write at the declared length"]
    W -->|Same| S["Skip the write"]
    S --> V["Check independent driver readback"]
    T --> V
    V -->|Match| R["Check what the source actually read"]
    V -->|Mismatch| F["Report unverified delivery"]
```

LG's `_EDID_CTRL_GetEDIDTable` can use built-in audio entries (selectors 9 and 19 here) or a dynamic per-input block (32). The speaker allocation is a separate input. Changing one shared entry misses the other path. A dynamic working copy can also be replaced on the next generation. Both experiments keep the choice local to one invocation.

| Replay | Data needed | What it tests |
|---|---|---|
| [`--c5-first-replay`](src/device/standalone/generate/first.rs) | Full stock and pending profiles known ahead of time | Choose the audio block before LG assembles the table. Verify the resulting image against the prediction. |
| [`--c5-handoff-replay`](src/device/standalone/generate/first/handoff.rs) | Current LG image and a recognized audio and speaker template | Adjust the newly assembled image once, before the writer sees it. No previously saved display layout is required. |

The second approach can follow an unfamiliar video layout within the [editor's supported formats](src/device/edid.rs). It still requires a known audio template. This distinction matters when a source changes video mode while the output remains the same.

## What the replay guarantees

1. Apply the [receiver and route policy](GENERATION.md). On eARC, use the intersection of verified receiver and C5 capabilities. On direct ARC and Optical, require independent confirmation for this connection and service instance and allow at most core. An inactive driver or an unconfirmed core route yields an offer without DTS on recognized inputs.
2. Match the selected input, selector, audio and speaker blocks to the observations. Reject changed context, an active return port, an absent input, an unknown build, native DTS handling or an unfamiliar template. A deferred case supplies no image. It cannot prevent LG from publishing its own profile.
3. Validate the entire 256- or 512-byte EDID. Keep the physical address, non-DTS descriptors, speaker data, other extensions and detailed timings. Move following data as needed and update the CTA offset and checksum. If space runs out, drop HD first, then core. Reverse the edit on scratch storage and require the original bytes exactly.
4. Once the choices are prepared, staging uses a caller-provided output buffer and up to 512 bytes for the reverse copy. It makes no heap allocations or service calls. Preparation and JSON processing do allocate.
5. Require the same `{port, epoch, attempt}` at each step. The caller must issue a new nonzero epoch on invalidation, including receiver replacement or service restart, and a new nonzero attempt for each generation on the same input. The replay checks equality within a case. It cannot detect a caller replaying a whole stale case or a route changing immediately after validation.

### Why the writer needs independent verification

The saved writer compared all 512 bytes even for a 256-byte EDID. It sent only the declared length. In 48 simulated write failures, the comparison cache still changed, the wrapper returned success and the next identical request skipped the driver. A service success or a matching cache can therefore hide a stale profile. An unchanged retry alone cannot establish recovery.

Read the driver independently and compare every declared byte with the expected bytes for that invocation. Even a match only establishes what the driver reports. A source may still have cached its earlier EDID. The replay accepts caller-supplied observations and has no way to authenticate their origin.

## Reproduce a handoff

Run from the supervisor directory. The synthetic source uses HDMI 1, the return path uses HDMI 2 and the receiver reports `3d04c0` and `5f4401`. The pending image has no DTS.

```sh
edid='00ffffffffffff0000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000010502031b0165030c001000835f00002c0f7f071507505706006754002626262626262626262626262626262626260000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000088'
snapshot='{
  "connection":7, "services":3, "driver":15, "model":"TrueHD+dts", "levels":[1,1,0,0],
  "menu":{"soundOutput":"external_arc","soundOutputDigital":"passThrough",
          "inputAudioFormatHDMI1":"bitstream","eArcSupport":"on"},
  "state":{"audioDeviceType":"arc","arcActivation":"eARC",
           "advancedEarcCapability":[{"hexSAD":"3d04c0"},{"hexSAD":"5f4401"}]},
  "info":{"arcHDMIPort":2,"eARC":true,"edidInfo":[
    {"port":1,"dynamicEdid":true,"SADs":"2c0f7f07150750570600675400","SADB":"835f0000"}]},
  "control":{"inputType":"hdmi","inputPort":1,"ctrlType":2,
             "sads":"2c0f7f07150750570600675400","sadb":"835f0000"}
}'
ticket='{"port":1,"epoch":5,"attempt":1}'
cargo run --quiet --locked -- --c5-handoff-replay <<EOF
[{"profile":"c5_33_31_69","epoch":5,"before":$snapshot,"after":$snapshot,
  "call":{"ticket":$ticket,"selector":32,"audio":"2c0f7f07150750570600675400","speaker":"835f0000"},
  "assembled":{"ticket":$ticket,"image":"$edid"}}]
EOF
```

Expect `phase` to be `assembled`, `changed` to be true, `offer` to be `limited_hd` and `expected` to be `47d61e9bf5bd58bf46aa97dc376e6442056795f57097d749c941f03bb3ab29ce`. The resulting audio block is `320f7f071507505706003d04c05f4401675400`.

Each mode accepts one array of 1–48 cases up to 65,536 bytes in total. Supply `readback` in the same shape as `assembled` with an independent observation to check delivery. A match yields `readback_match`. A different ticket or image yields `deferred`. In this example, supplying the original `$edid` as the readback simulates a failed write.

For the earlier point in generation, supply `plan` containing one [generation request](GENERATION.md), plus `epoch` and `call` as above. Leave `assembled` out initially. A `prepared` result supplies `local_audio` for that call or null to keep the original. For built-in selectors leave `call.audio` empty. For selector 32 supply the full incoming audio block. Use `assembled` with LG's **result after the audio choice** for this mode. In the handoff mode, `assembled` always means LG's **original image before the Rust edit**.

## Offline evidence

The Rust tests include [invocation checks](src/device/standalone/generate/first/tests.rs) and [handoff tests](src/device/standalone/generate/first/handoff/tests.rs). Run `cargo test --locked --all-targets`. The additional comparisons below used private recordings and a saved copy of LG's HDMI library under emulation. The hardware write and hot-plug callbacks were simulated. The library and recordings are excluded from this repository.

| Check | Result |
|---|---|
| Four simulated input roles × four video layouts × 20 route and capability cases | Both methods matched the complete LG-generated target in 320/320 cases. The targets were 144 without DTS, 96 core only and 80 with limited HD. |
| Changes to a base display field and its checksum | All 320 variations survived the handoff. |
| Earlier 56 recorded and synthetic cases | 38 matching images and 18 matching deferrals. Seven additional saved profiles matched the prior planner under simulated context, including four exact core digests. |
| Handoff readback | All 320 matching observations accepted. All 272 unchanged old images after an edit rejected, plus 272 other invalid cases. |
| Writer sequence | Both approaches produced 208 driver requests and 112 skips. All 320 immediate repeats of the first sequence skipped another write. |
| Changing image size on the same connector | 32 size changes. LG cleared the unused tail in all 16 shrinks. Twelve identical repeats skipped writes. Deliberately varying only padding triggered 12 redundant writes in a separate control. |
| Platform comparison | Native Linux and emulated 32-bit ARM agreed. The replay has no real-time deadline or timing guarantee. |

The 272 edits compare each image with the incoming LG proposal. The 208 driver requests compare the result with the writer's **previous** cached image. Several different proposals can lead to the same outgoing EDID.

## What still needs hardware evidence

* Establish which component publishes first on cold power-up, wake, input connection and output changes. Check whether the required receiver and driver observations exist before then.
* Demonstrate a supported way to supply a per-call result before comparison, with a final check that the invocation is still current. Leave LG's own generation untouched when the evidence is ambiguous. Measure any interval in which the native offer is too broad.
* Compare the first independent driver readback and the source's actual EDID. Verify that an output change never briefly offers HD on a core-only path. Verify rollback after a mismatch and audio lock separately.

Until these checks pass, retain the existing independent observer and recovery path. A successful offline comparison alone cannot establish that a supervisor starts early enough to control initial negotiation.
