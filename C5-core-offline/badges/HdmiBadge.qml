import QtQuick 2.12
import QtQuick.XmlListModel 2.0

// Controller for a bounded display test. The reader never changes the route.
// Consume only a non-executable, short-lived record for the active HDMI port.
Item {
    id: hdmiFallback
    visible: false
    property bool watching
    property string inputApp
    property string sessionKey
    property url recordUrl
    property string resolved: ""
    property string candidate: ""
    property int sequence: 0
    property double stamp: 0
    readonly property string key: watching && /^com\.webos\.app\.hdmi[1-4]$/.test(inputApp)
                                  && sessionKey ? inputApp + "/" + sessionKey : ""

    function fresh(value) {
        var age = Math.floor(Date.now() / 1000) - value
        return isFinite(value) && value > 0 && age >= 0 && age <= 2
    }
    function clear() {
        stamp = 0
        sequence = 0
        candidate = ""
        resolved = ""
    }
    function consume(row) {
        if (!key || !row || row.socket !== inputApp.slice(-1)
                || !/^[1-9][0-9]{0,8}$/.test(row.serial)
                || !/^[1-9][0-9]{8,10}$/.test(row.observed)
                || !fresh(Number(row.observed))
                || Number(row.observed) < stamp || Number(row.serial) < sequence
                || (row.mode !== "DTS" && row.mode !== "DTS_HD")) {
            clear()
            return
        }
        var next = "AUDIO_CODEC_" + row.mode
        if (sequence === Number(row.serial)) {
            if (next !== candidate || stamp !== Number(row.observed)) clear()
            return
        }
        resolved = next === candidate && Number(row.serial) === sequence+1 && fresh(stamp) ? next : ""
        candidate = next
        sequence = Number(row.serial)
        stamp = Number(row.observed)
    }
    onKeyChanged: clear()
    XmlListModel {
        id: sample
        source: hdmiFallback.key ? hdmiFallback.recordUrl : ""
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
        interval: 230
        repeat: true
        running: hdmiFallback.key.length > 0
        onTriggered: {
            if (!hdmiFallback.fresh(hdmiFallback.stamp)) hdmiFallback.clear()
            if (sample.status !== XmlListModel.Loading) sample.reload()
        }
    }
}
