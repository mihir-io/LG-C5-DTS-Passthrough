//! Inject our reader into the verified local panel. No LG file is shipped.
use super::*;

const STOCK: &str = "905d59e755969a598e3901271dfa17145ceb3144746f6d15a97884f2e7e910a8";
pub(super) const EXPECTED: &str =
    "90d1ab09510fe351997adadeebfbb9ddee24f29e828647813b15511805928f68";
const READER: &str = r#"
    Item {
        id: hdmiFallback
        visible: false
        property string app: systemProperties.appId || ""
        property string pipeline: systemProperties.pipelineId || ""
        property bool panelOpen: isDetailBanner
        // Load the RAM record once on input activation, even on PCM.
        // Periodic observation still requires a matching, unknown codec.
        readonly property bool activeInput: systemProperties.isAppActivated
            && /^com\.webos\.app\.hdmi[1-4]$/.test(app)
        readonly property bool watching: activeInput && systemProperties.isMonitorInput && pipeline.length > 0
            && (!inputAudio || !inputAudio.audioCodecType || inputAudio.audioCodecType === "AUDIO_CODEC_UNKNOWN")
        readonly property string key: watching ? app + "/" + pipeline : ""
        property double stamp: 0
        property int sequence: 0
        property string candidate: ""
        property string resolved: ""
        function fresh(value) {
            var age = Math.floor(Date.now() / 1000) - value
            return value > 0 && age >= 0 && age <= 2
        }
        function selected() {
            return watching && panelOpen && fresh(stamp) ? resolved : ""
        }
        function clear() {
            stamp = 0
            sequence = 0
            candidate = ""
            resolved = ""
        }
        function consume(row) {
            if (!watching || !row || row.socket !== app.slice(-1)
                || !/^[1-9][0-9]{0,8}$/.test(row.serial)
                || !/^[1-9][0-9]{8,10}$/.test(row.observed)
                || !fresh(Number(row.observed))
                || (row.mode !== "DTS" && row.mode !== "DTS_HD")) {
                clear()
                return
            }
            var n = Number(row.serial), t = Number(row.observed)
            var next = "AUDIO_CODEC_" + row.mode
            if (n === sequence) {
                if (next !== candidate || stamp !== t) clear()
                return
            }
            var confirmed = next === candidate && n === sequence+1 && t >= stamp && fresh(stamp)
            candidate = next
            sequence = n
            stamp = t
            resolved = confirmed ? next : ""
        }
        onKeyChanged: clear()
        onResolvedChanged: if (panelOpen) root.inputAudioInfoUpdated()
        onPanelOpenChanged: if (panelOpen) root.inputAudioInfoUpdated()
        XmlListModel {
            id: sample
            source: hdmiFallback.activeInput ? "file:///tmp/c5-dts-panel/live.xml" : ""
            query: "/audio/reading"
            XmlRole { name: "socket"; query: "@socket/string()" }
            XmlRole { name: "mode"; query: "@mode/string()" }
            XmlRole { name: "serial"; query: "@serial/string()" }
            XmlRole { name: "observed"; query: "@observed/string()" }
            onStatusChanged: {
                if (status === XmlListModel.Ready)
                    hdmiFallback.consume(count === 1 ? get(0) : null)
                else if (status === XmlListModel.Error || status === XmlListModel.Null)
                    hdmiFallback.clear()
            }
        }
        Timer {
            interval: sample.status === XmlListModel.Error ? 3000 : 320
            repeat: true
            running: hdmiFallback.watching
            onTriggered: {
                if (!hdmiFallback.fresh(hdmiFallback.stamp)) hdmiFallback.clear()
                if (sample.status !== XmlListModel.Loading) sample.reload()
            }
        }
    }
"#;
const SELECT: &str = r#"        var labelCodec = inputAudio && inputAudio.audioCodecType
        if (!labelCodec || labelCodec === "AUDIO_CODEC_UNKNOWN")
            labelCodec = hdmiFallback.selected()
        switch (labelCodec) {"#;

pub(super) fn compose(input: &str) -> Result<String> {
    check(sha(input.as_bytes()) == STOCK, "unrecognized HDMI panel")?;
    let mut out = input.to_owned();
    let binding = format!("    id: root\n{READER}");
    for (from, to) in [
        ("    id: root\n", binding.as_str()),
        (
            "import QtQuick 2.12",
            "import QtQuick 2.12\nimport QtQuick.XmlListModel 2.0",
        ),
        (
            "if (inputAudio === null) {",
            "if (!inputAudio && !hdmiFallback.selected()) {",
        ),
        ("        switch (inputAudio.audioCodecType) {", SELECT),
    ] {
        check(out.matches(from).count() == 1, "ambiguous HDMI panel")?;
        out = out.replacen(from, to, 1);
    }
    check(
        sha(out.as_bytes()) == EXPECTED,
        "unexpected HDMI panel result",
    )?;
    Ok(out)
}

#[cfg(test)]
#[test]
fn refuse_other_revisions() {
    assert!(compose("import QtQuick 2.12\n    id: root\n").is_err());
    assert_eq!(EXPECTED.len(), 64);
    assert_ne!(STOCK, EXPECTED);
}
