# DTS core extraction in the C5 HDMI path

**Offline result** — The [Rust example](examples/hdmi_core.rs) copies the embedded DTS core byte for byte from the tested DTS-HD MA packets. The C5 still needs a way to get that data into its output pipeline. The live supervisor and driver are unchanged. Regular ARC and Optical still advertise core only.

## What the C5 does

The following checks used the saved 33.31.69 kernel and DSP images, earlier isolated Optical traces and a read-only inventory of audio devices on the TV. No on-device stream was opened for this investigation.

| HDMI processor output | Observed role | Implication |
| --- | --- | --- |
| 0 | The parser reads the embedded core length. When an extension follows, it adds that length and returns the total. The earlier graph sent this branch to the decoder. | Shortening the return value here alone would leave the encoded passthrough branch unchanged. |
| 1 | The HDMI feed routine queues reordered carrier data before the parser runs. The input graph connects it to the bypass queue. | Conversion would need new burst framing and matching output parameters before forwarding the data. |
| 2 | A conditional branch supplies the input buffer to another output before reordering. Its counter is the one labeled `capture_count` in the HDMI diagnostics. | A possible observation point. It had zero counts and no connection in both saved runs. No sample was obtained from it. |

The limited DSP replay interpreted the actual instructions on the core and short-extension branches of the frame-size function. Across 3,000 paired frames, the intermediate value equaled the core length and the return value equaled the complete MA frame length. Removing the extension gave the core length alone. The earlier MA capture independently counted 200,832 bytes over 96 frames of 2,092 bytes each. The paired core capture counted 2,012 bytes per frame. See [the original comparison](VALIDATION.md).

The saved driver builds HDMI links for outputs 0 and 1. Replaying all nine choices of the sound-output capture control gave two mixer choices, two decoder choices and five output choices. None selected the HDMI processor's raw output. Enabling the encoded-stream flag in that isolated function simply returned success without adding the PCM converter. The six LG capture devices in the live inventory therefore do not establish access to raw HDMI packets. DSP output numbers are internal paths, unrelated to HDMI socket numbers.

## What the example accepts

Input starts exactly at a burst boundary. The default layout is a 32,768-byte type IV, subtype 4 burst with big-endian 16-bit words. The alternate layout models a 65,536-byte period of 32-bit slots using the C5 high-bit-rate reorder sequence. Each group of 32 input bytes supplies offsets 3, 2, 7, 6 through 31, 30. The slot inputs were synthesized from the reference carrier. The optional raw output's actual buffer layout is unverified.

The example checks the wrapper, payload and padding lengths, normal core header and duration, bounded 4-byte-aligned core size, extension boundary, short extension header CRC and synchronized XLL prefix. It accepts a deliberately limited 48 kHz, 512-sample core profile. It cannot verify arbitrary audio content, detect all discontinuities, resynchronize at a random offset or decode a coreless stream. A failure stops the run before emitting the offending burst. Prior complete bursts may already have been written.

Each recovered core is copied unchanged into a fresh 2,048-byte type I burst. The length field counts bits. The rest of that period is zeroed. Both periods represent 512 samples at 48 kHz, about 10.67 ms. Waiting for a complete period requires buffering. That calculation does not predict measured lip sync on a TV.

## Checks

Run from the supervisor directory. These commands do not require a device.

```sh
cargo test --locked --example hdmi_core
cargo clippy --locked --all-targets -- -D warnings
```

The example reads binary standard input and writes binary standard output for file comparisons. Add `--hbr-slots` for the alternate layout. Its output is in the modeled DSP word order. Files, original test media, firmware and recordings stay outside the repository.

| Test material | Result |
| --- | --- |
| Two generated 16-second 5.1 clips | All 3,000 frames matched the original 1,024-byte or 2,012-byte cores. The second clip contained 34 distinct full frame sizes, from 2,092 to 3,472 bytes. |
| Eight independent core-bearing XLL fixtures | All 48 frames matched the reference bursts. These include 5.1, 6.1 and 7.1 source material. Channels and sample rates in the extracted core can differ from the lossless presentation. |
| One extension-only XLL fixture | All three access units, wrapped individually for this negative check, stopped with no output. |
| Structural checks | Split reads, nonzero unused slot bits, malformed lengths, header corruption, invalid padding, unsupported input, truncation and independent restarts. |

The two input layouts were compared on a native Linux build and under ARMv7 emulation. In addition to matching the original generated cores, the repacked output matched FFmpeg 8.0 after swapping each 16-bit word. Decoding the repacked generated clips reproduced the PCM from their original DTS cores. No comparison assumes that a core is equivalent to lossless MA audio.

Independent references were FFmpeg's [DTS core filter](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/bsf/dca_core.c), [IEC burst muxer](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavformat/spdifenc.c), [extension parser](https://github.com/FFmpeg/FFmpeg/blob/n8.0/libavcodec/dca_exss.c) and [FATE decoder fixtures](https://fate-suite.ffmpeg.org/dts/dcadec-suite/).

## Remaining question

Can an isolated test observe bounded copies from output 2 without blocking HDMI processing or changing the audible route? If that is possible, compare the observed word order and burst boundaries with the reference. A separate return path must accept 48 kHz non-PCM core bursts, discard stale data on a source or route change, and report a fresh core event. Require independent evidence of the payload and transport before connecting an output to a receiver. Keep the working source-side fallback in place while that remains unresolved.
