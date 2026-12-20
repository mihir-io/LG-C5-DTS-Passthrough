# HDMI information badges

## Packaged display support in 0.1.10

LG already has artwork for these formats. On the tested C5, LG reported an unknown badge codec even while the HDMI hardware and eARC path were carrying DTS. The [Rust supervisor](../supervisor/src/device/launcher/app/badge.rs) now supplies the missing display value in both startup modes. The kernel audio module is unchanged.

When enabling DTS, choose the source under **Set up HDMI badges**. This step is optional. Expand the HDMI input details while audio is playing. If an old panel has no badge, open **DTS Passthrough → Manage → Refresh HDMI badges**, choose the source and confirm. The app omits the TV's audio return port. The action can briefly interrupt picture and sound. A new input process or reboot can bring back a cached panel. A missing badge alone does not diagnose an audio failure.

| Condition | What the expanded panel shows |
| --- | --- |
| webOS supplies a known codec | LG's original label, including PCM, Dolby and any explicit DTS:X indication |
| Unknown codec, verified 48 kHz DTS | DTS |
| Unknown codec, verified 192 kHz DTS-HD | DTS-HD. The transport alone cannot identify Master Audio or DTS:X. |
| Other input, inactive pipeline, ambiguous decoder, mute, missing or expired readings | No added badge |

### How it works

1. During an authorized session the supervisor verifies the installed HDMI QML controller against the stock SHA-256 and composes a [small reader](../supervisor/src/device/launcher/app/badge/panel.rs) on the TV. It checks the combined digest before exposing the copy with a single file bind mount. The release contains no LG panel or artwork. An unfamiliar panel leaves this feature unavailable.
2. After audio verification, resident heartbeats request [independent hardware observations](../supervisor/src/device/launcher/app/badge/evidence.rs). The observer checks driver ownership, acceptance, clock, sample rate, a single active unmuted decoder, its HDMI port and requested format, and unmuted eARC passthrough. Slow reads can lose the label. The audio owner never waits for those hardware reads.
3. The publisher replaces a small XML record in RAM at `/tmp/c5-dts-panel/live.xml`. The reader matches the active input and session. It accepts two consecutive consistent records and rejects timestamps over two whole seconds old or in the future. Once a format settles, the panel can use the confirmed label immediately on opening. If the source just changed it may take several seconds.
4. When the session ends, the supervisor withdraws the record and detaches its own overlay. Disable and removal can also clean up a verified abandoned overlay. Neither display failure nor refresh grants permission to load the driver or change an audio setting.

### Cached panels

LG can resume an HDMI app from a saved process without reading the current QML. The [manual refresh](../supervisor/src/device/launcher/app/badge/refresh.rs) requires the management app in front, the current installation, an active or listening session, and the verified overlay. Only the explicitly chosen background HDMI app can be closed. A separate process temporarily moves the empty preload marker in RAM for the launch and restores the same inode on completion, pipe closure or a four-second deadline. A conflicting file is never overwritten. Ordinary playback never closes an app or suspends preloading. No HDMI service restart is used.

Starting in 0.1.10, the panel opens the RAM record when an HDMI input becomes active, even with a native PCM or Dolby label. Repeated polling and fallback rendering still require a missing or unknown native codec. The controller watches for a read of the record during the requested launch and checks which input reached the foreground. A successful launch alone no longer counts as confirmation. A read confirms access to the data. Checking the displayed label still requires a live stream.

### Tests and limits

The 0.1.8 build was checked offline. Rust and offscreen Qt exercised 105 C5 observations. Additional checks covered all port mappings, both decoder slots, native priority, expired observations, cancellation, return-port rejection, marker restoration and refusal to overwrite a replacement marker. A private Linux mount namespace with a RAM filesystem exercised repeated attach and release, an abandoned mount, recovery and rejection of a changed controller. These tests cannot establish the behavior of the webOS process cache or mount visibility on a live TV. The 0.1.10 hardware check used the packaged reader on the C5. The expanded input panel displayed PCM for the control, DTS for the core signal and DTS-HD for the Master Audio signal after setup. A fresh panel stayed active across changes of format. This test does not establish cache behavior across cold boots.

## Earlier single-input prototype

The experiment adds a display-only fallback to the expanded HDMI input panel. The panel already knows how to render DTS and DTS-HD. When its codec field is missing or unknown, a temporary QML item reads a short-lived observation of passthrough. All known LG codec values take priority. An HD transport by itself cannot distinguish MA, Express or DTS:X.

## Test boundary

The source here contains the original QML item and the workstation adapter. The adapter checks the owner's local controller against the tested SHA-256 and builds a copy in memory for a single selected HDMI input. It writes to standard output. No LG resources, modified LG file, firmware or launch scripts are included. Keep any combined output private. This prototype has a 115-second display deadline and requires the lab controller. There is no persistent installation or standalone publisher.

The laptop watches the foreground HDMI pipeline, matching decoder slot, source feedback, audio packets, sampling rate, unmuted eARC path and the resident supervisor's accepted-format event. It uses the hardware codec and active stream as evidence. The test controller publishes a small XML record, replaced atomically in RAM. It sends NONE for missing evidence. The UI never calls the diagnostic service and has no control over the audio path.

The illustrative data shape for HDMI 3 is

```xml
<audio><reading socket="3" mode="DTS_HD" serial="42" observed="1700000000"/></audio>
```

The file is named `/tmp/c5-badge-hdmiN/live.xml` for port N. The record contains a socket number, a mode of DTS, DTS_HD or NONE, an increasing sequence number and a whole-second timestamp from the TV. There are no device identifiers, media titles or commands. The reader requires two successive matching records with consecutive sequence numbers. It discards old or future timestamps, ignores duplicate observations, and clears on a new session, a native codec, a change of format or a signal that has aged past two whole seconds.

The item keeps the last confirmed observation available while the input is active, including when the panel is closed. It checks freshness again synchronously at display time. Only an open panel can use the fallback. During acquisition the label remains empty until there is enough evidence.

## Verification

See the [live observations](../supervisor/VALIDATION.md#temporary-hdmi-badges). Offline Qt tests exercised actual XML reloads, wrong ports, transitions, expired observations, panel closure and native labels. The private tests replayed 105 recorded readings. The packaged implementation above replaces the lab publisher.
