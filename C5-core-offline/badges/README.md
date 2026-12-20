# HDMI information badges

## Packaged display support in 0.1.11

LG already has artwork for these formats. On the tested C5, LG reported an unknown badge codec even while the HDMI hardware and eARC path were carrying DTS. The [Rust supervisor](../supervisor/src/device/launcher/app/badge.rs) now supplies the missing display value in both startup modes. The kernel audio module is unchanged.

**Enable DTS** prepares all four HDMI panels in the background. Leave the manager open until the progress message clears. The same refresh runs when you change the startup mode of an enabled installation. The manager stays in front and there is no input picker during either operation.

If a badge is missing during playback, open **Manage → Refresh HDMI badges**, choose the affected input and confirm. This manual fallback opens that input and may briefly interrupt picture and sound. It excludes the audio return port. A new process or a reboot can bring back an older panel. A missing badge alone does not diagnose an audio failure.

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

LG can resume an HDMI app from a saved process without reading the current QML. Both refresh paths verify the installed release, confirm the manager is in front and wait until the supervisor is listening or loaded with the verified overlay attached.

The [automatic path](../supervisor/src/device/launcher/app/badge/refresh/background.rs) handles HDMI 1 through 4 one at a time. It closes a cached viewer, waits for its exit and uses LG's partial preload with hidden launch and no splash. It also prepares the viewer for the return socket. This only touches the viewer. It has no operation to select that input, change the return link, adjust sound settings or restart an HDMI service. The separate audio enable step can still cause a source to reconnect when its advertised formats change.

For each viewer the controller observes a new open of the mounted QML file after its own verification reads. It checks that the process was launched in partial mode for the expected HDMI app, then checks all four process IDs again at the end. Losing the manager or session stops the operation. An incomplete refresh leaves audio enabled and directs the user to Manage. Ordinary playback and unattended boot do not run this batch.

The [shared launch guard](../supervisor/src/device/launcher/app/badge/refresh.rs) temporarily moves the empty preload marker in RAM for one launch and restores the same inode on completion, pipe closure or a four-second deadline. A conflicting file is never overwritten.

The panel opens the RAM record when an HDMI input becomes active, even with a native PCM or Dolby label. Repeated polling and fallback rendering still require a missing or unknown native codec. For manual refresh, the controller watches for a read of the record during the requested launch and checks which input reached the foreground. A successful launch alone no longer counts as confirmation. A read confirms access to the data. Checking the displayed label still requires a live stream.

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
