// Workstation-only lab adapter. Reads the owner's controller and writes a
// temporary copy to stdout. No system paths or installation operations.
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const stockHash = '905d59e755969a598e3901271dfa17145ceb3144746f6d15a97884f2e7e910a8'
function replaceOnce(source, from, to) {
    if (source.split(from).length !== 2) throw Error('Unexpected controller structure')
    return source.replace(from, () => to)
}

export function compose(stock, port) {
    if (createHash('sha256').update(stock).digest('hex') !== stockHash)
        throw Error('This controller version has not been tested')
    if (!Number.isInteger(port) || port < 1 || port > 4) throw Error('Invalid HDMI socket')
    let item = readFileSync(new URL('HdmiBadge.qml', import.meta.url), 'utf8').replace(/\r\n/g, '\n')
    item = item.slice(item.indexOf('Item {'))
    const binding = [
        '    id: hdmiFallback',
        '    inputApp: systemProperties.appId || ""',
        '    sessionKey: systemProperties.pipelineId || ""',
        '    recordUrl: "file:///tmp/c5-badge-hdmi' + port + '/live.xml"',
        '    property bool panelOpen: isDetailBanner',
        '    watching: badgeDeadline.running && systemProperties.isAppActivated',
        '              && systemProperties.isMonitorInput && inputApp === "com.webos.app.hdmi' + port + '"',
        '              && (!inputAudio || !inputAudio.audioCodecType || inputAudio.audioCodecType === "AUDIO_CODEC_UNKNOWN")',
        '    onResolvedChanged: {',
        '        if (panelOpen) root.inputAudioInfoUpdated()',
        '        if (typeof logger !== "undefined" && logger) logger.i("C5View", {badge: resolved})',
        '    }',
        '    onPanelOpenChanged: {',
        '        if (panelOpen) {',
        '            root.inputAudioInfoUpdated()',
        '            if (typeof logger !== "undefined" && logger) logger.i("C5ViewOpen", {ready: selected()})',
        '        }',
        '    }',
        '    function selected() { return watching && panelOpen && fresh(stamp) ? resolved : "" }',
        '    Timer { id: badgeDeadline; interval: 115000; running: true; repeat: false }'
    ].join('\n')
    item = replaceOnce(item, '    id: hdmiFallback', binding)
    let out = replaceOnce(stock.toString('utf8'), '    id: root\n',
        '    id: root\n\n' + item.trimEnd().split('\n').map(line => '    ' + line).join('\n') + '\n')
    out = replaceOnce(out, 'import QtQuick 2.12', 'import QtQuick 2.12\nimport QtQuick.XmlListModel 2.0')
    out = replaceOnce(out, 'if (inputAudio === null) {', 'if (inputAudio === null && !hdmiFallback.selected()) {')
    const select = [
        '        var labelCodec = inputAudio && inputAudio.audioCodecType',
        '        if ((!labelCodec || labelCodec === "AUDIO_CODEC_UNKNOWN") && hdmiFallback.watching)',
        '            labelCodec = hdmiFallback.selected()',
        '        switch (labelCodec) {'
    ].join('\n')
    return replaceOnce(out, '        switch (inputAudio.audioCodecType) {', select)
}

if (process.argv[1] && pathToFileURL(resolve(process.argv[1])).href === import.meta.url) {
    if (process.argv.length !== 4) throw Error('Supply a local controller file and HDMI number')
    process.stdout.write(compose(readFileSync(process.argv[2]), Number(process.argv[3])))
}
