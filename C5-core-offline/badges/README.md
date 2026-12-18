# HDMI detail banner prototype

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

See the [live observations](../supervisor/VALIDATION.md#temporary-hdmi-badges). Offline Qt tests exercised actual XML reloads, wrong ports, transitions, expired observations, panel closure and native labels. The private tests replayed 105 recorded readings. A future on-TV implementation would need a Rust publisher tied to the actual active audio route and app lifetime.
