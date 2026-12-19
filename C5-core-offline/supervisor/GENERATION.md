# Choosing the DTS offer before an HDMI player reads it

An HDMI player reads an EDID to choose what to send the TV. The other end of the chain can have different capabilities. One recorded return path reported `5f5401` for DTS-HD. LG offered the player `5f7e07`, with more sample rates and flags. In four direct ARC recordings the selected input initially offered HD even though the intended output was core only. A later correction can arrive after the player has chosen a track.

The Rust [generator](src/device/standalone/generate.rs) computes what the **first** offer should contain from recorded or synthetic data. The [observer](src/device/standalone.rs) separately describes the EDID that actually reached each input. Only the observer is connected to live readback. This change does not install or call a publisher.

The [first EDID experiments](FIRST_EDID.md) test two places to apply this policy. The handoff replay uses the image LG just assembled and can handle a new display layout without a saved copy of the full profile.

```mermaid
flowchart LR
    S["Saved receiver descriptors"] --> R["Classify complete entries"]
    R --> P["Limit by output, settings and driver"]
    I["Input and return port roles"] --> P
    C["Connection-specific confirmation"] --> P
    L["Stock image and LG proposal"] --> V["Validate exact stock recovery and selector"]
    P --> F["Fit only allowed DTS descriptors"]
    V --> F
    F --> Q{"Same context and reversible bytes?"}
    Q -->|Yes| O["Offline candidate and digest"]
    Q -->|No| D["Defer without an image"]
```

## Choosing an offer

| Stable observation | Candidate for a connected bitstream input |
|---|---|
| eARC with compatible core and a qualifying HD entry | `3d04c0` plus `5f4401` or `5f5401` |
| eARC with compatible core alone, or HD flags outside the tested policy | `3d04c0` |
| eARC with no compatible core entry, including HD alone | Original profile without added DTS |
| Direct ARC or Optical with independent core confirmation for this connection and service instance | `3d04c0` only |
| ARC or Optical without confirmation, speakers, Bluetooth, Auto, PCM, inactive driver or inactive model setting | Original profile without added DTS |
| Missing eARC capability table, invalid image, ambiguous template, changed observation, absent input, active return socket, unverified build or native DTS | Defer with a reason and no candidate |

The [receiver classifier](src/device/standalone/receiver.rs) checks a complete three-byte Short Audio Descriptor at a time. The format and maximum channel count share the first byte, sample rates occupy the second, and the last byte depends on the format. The rules below are conservative choices for this project. A rejected descriptor does not establish that the receiver cannot decode that format.

* Core requires a DTS entry for at least six channels, 48 kHz and at least 1,536 kbit/s. The candidate advertises only the tested six-channel 48 kHz profile.
* The MA candidate requires a single eight-channel HD entry listing 48 and 192 kHz, with bit zero set in the last byte and no flags outside the low three bits. It retains 96 kHz only if that same qualifying entry includes it. It offers only the MA flag. A valid 48 kHz entry beside a separate 192 kHz entry cannot satisfy the rule.
* Repeated and reordered entries are allowed. Unknown HD flags never enable HD. A malformed row invalidates the report. The parser bounds the table at 64 entries. `hd_present` describes detection even when `ma_rates` is absent.
* `x_p1_reported` is a diagnostic hint based on [a C4 firmware observation](https://rorygallagher2024.github.io/glasshouse/development/TV-RESEARCH/#hdmi-audio-capability-reporting-on-the-c4-webos-1031). It never authorizes advertising DTS:X or claims a stream carried that metadata. The measured C5 pairing is retained as `measured_pair` for the bounded historical trial.
* Direct ARC may retain stale eARC rows or list only Dolby and PCM. Optical supplies no receiver report in this setup. The observer flags these paths as unconfirmed. An offline recording can supply independent proof with `core_for`. A physical installation would still need a trustworthy source for that proof. Replacing a receiver, changing the output or restarting a service invalidates it.

## Keeping a proposal separate from a readback

1. Use the same input's stock EDID and the **pending** LG image. Both must be complete 256- or 512-byte images. The [editor](src/device/edid.rs) checks the extension count, checksums, CTA data blocks, physical HDMI address, timings and speaker layout. Strip only recognized DTS combinations from the proposal and require exact equality with stock. A changed video mode needs a new baseline.
2. For a dynamic input, match the proposal to the unique per-port audio and speaker records. The control can still show the original or already show the proposed audio. For the observed built-in Optical entry, require empty control strings and the known original audio block. Reject a stale built-in selector on ARC or eARC.
3. Compute the offer. If a 19-byte audio limit or available CTA space prevents adding both entries, try core, then stock. Never remove another format or a display timing to make room. `capacity_limited` identifies this case. The `offer` field describes the final bytes.
4. Verify that generating again makes no change and removing the generated DTS entries reproduces the original image exactly. A changed context produces only a deferral. If a future integration ever publishes an image, capture the actual readback. The [restore comparison](src/device/edid/restore.rs) requires matching context and a saved publication digest for the specific offer. An unrelated layout change remains review-only.

The replay models the two observations supplied by its caller. It cannot guarantee a TV process holds the same state until publication. A deferred result grants no permission to send an unrestricted LG proposal. Real integration still needs to establish where the first profile can be controlled on **both** paths, including during startup, wake and output changes.

## Reproduce offline

Run this synthetic example from the supervisor directory in a Linux shell with Cargo and the locked dependencies available. It describes a receiver reporting 48 and 192 kHz without 96 kHz. The input image is a parser fixture, unsuitable for a real display.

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
cargo run --quiet --locked -- --c5-generate-replay <<EOF
[{"profile":"c5_33_31_69","port":1,"stock":"$edid","proposed":"$edid",
  "before":$snapshot,"after":$snapshot}]
EOF
```

Expect `offer` to be `limited_hd` and `edit.target` to be `320f7f071507505706003d04c05f4401675400`. Replacing `5f4401` with `5f5403` should yield `5f5401` in the HD slot. Removing the HD entry should leave core. Change only the second observation to simulate a race.

The command reads one JSON array of 1 to 48 requests, up to 65,536 bytes in total. Each result contains either `deferred` or the proposed image, edit, route, reason, detected receiver fields and effective offer. The closed request and snapshot envelopes contain raw LG subrecords. The caller provides nonzero `connection` and `services` identifiers and changes them on any new connection or relevant service restart, including replacements that report identical formats. `driver` is zero for an absent driver. `levels` lists HDMI presence in socket order. To simulate a verified Optical session, the optional snapshot field `"core_for":{"route":"optical","connection":7,"services":3}` must match the actual route and both identifiers. Use `arc` for direct ARC.

## Validation boundaries

* `cargo test --locked --all-targets` includes [generator tests](src/device/standalone/generate/tests.rs) and [receiver tests](src/device/standalone/receiver/tests.rs). They permute input and return roles across all four sockets, exercise two image sizes, check 12,192 combinations of channels, sample rates and selected detail bytes, and cover stale snapshots, capacity, malformed entries and restoration.
* Linux and emulated 32-bit ARM release builds produced identical outputs on 56 additional cases mixing saved C5 images and simulated contexts. Eighteen deferred, 12 returned stock and 26 produced DTS offers. All 26 returned the original digest in the independent restoration replay. The direct ARC comparisons used saved proposals, a simulated confirmation and the corresponding restricted readbacks. The Optical case used a captured profile with a simulated active input and confirmation.
* The same builds preserved all 2,249 prior session decisions, 34 fault stops, eight previous EDID calculations and 14 previous restore comparisons. The 26 route reports matched after excluding the added receiver diagnostics.
* A separate local emulation of the saved HDMI library copied all eight resulting audio blocks in 128 ordered transitions across two internal model selectors. All 16 stock controls matched before and after. This exercises LG's dynamic copy routine, including when given Optical-shaped data. It does not show that the built-in selector will consume a dynamic block or that a player will accept the new HD offer.

The receiver parsing and offer comparisons can be reused for another LG family. `c5_33_31_69` is the only enabled generation profile. `native_dts` explicitly leaves native handling alone. Any other profile defers. Each additional build needs verified service field meanings, port roles, selector behavior, audio capacity and driver compatibility. Neither an LG model name nor the shared webOS version establishes those facts.
