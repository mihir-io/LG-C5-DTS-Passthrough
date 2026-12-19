//! Reconstruct one HDMI request from the TV's retained event history.
//! Nothing here owns a receipt, changes a route or issues a decoder command.
use super::*;

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
pub(super) struct Request {
    pid: u32,
    started: u64,
    input: u8,
    slot: usize,
    code: u32,
    mode: u64,
    reader: u32,
    codec: u64,
    decoder: u32,
    pub(super) failed: u64,
}

pub(super) fn capture(
    log: &str,
    after: u64,
    services: &Value,
    port: usize,
    slot: usize,
    code: u32,
) -> Result<Request> {
    // systemd service times use CLOCK_MONOTONIC. Only compare across
    // clocks on the measured cold-start path without a kernel suspend.
    check(
        number("/sys/power/suspend_stats/success")? == 0,
        "suspend since boot",
    )?;
    let awake = standby::awake();
    let end = now();
    check(end.abs_diff(awake) < 50_000, "ambiguous boot clock")?;
    parse(log, after, end, services, port, slot, code).ok_or("incomplete HDMI request")
}

#[derive(Clone, Copy)]
enum State {
    Empty,
    Mode(u64, u32),
    Codec(u64, u32, u64, u32),
    Failed(Request),
}

// A new signal or decoder operation invalidates the *whole* request,
// including a later reuse of exactly the same slot, format and port.
fn parse(
    log: &str,
    after: u64,
    end: u64,
    services: &Value,
    port: usize,
    slot: usize,
    code: u32,
) -> Option<Request> {
    let pid = evidence::service_pid(services).ok()?;
    let started: u64 = services["extinput-integration.service"]
        .as_str()?
        .split_once("\nActiveEnterTimestampMonotonic=")?
        .1
        .parse()
        .ok()?;
    let input = driver_index(port).ok()?;
    if slot > 1 || started == 0 || started >= end || after >= end {
        return None;
    }
    let (label, format) = match code {
        48 => ("DTS", "4(DTS)"),
        51 => ("DTS_HD", "202(DTS_HD)"),
        _ => return None,
    };
    let port_key = format!("hdmi audio type is changed, port {input} type ");
    let mode_key = format!(" -> {format}.");
    let unsupported = format!(": codec {code} ({label}) is not suppported");
    let failed = format!(": audio decoder codec is not setted, index {slot} .");
    let mut state = State::Empty;
    let mut last = 0;
    let mut history = false;
    for row in log.lines() {
        // Never infer continuity across a reported gap. A later *complete*
        // sequence can still stand on its own.
        if [
            "messages dropped",
            "callbacks suppressed",
            "messages suppressed",
            "PM: suspend",
            "PM: resume",
            "Restarting tasks",
        ]
        .iter()
        .any(|s| row.contains(s))
        {
            state = State::Empty;
            history = false;
            continue;
        }
        let time = crate::output::stamp(row);
        if !row.contains("alsa_decoder_") {
            history |= time.is_some_and(|t| t < end);
            continue;
        }
        let t = time?;
        let (who, task) = evidence::caller(row)?;
        if who != pid {
            history |= t < end;
            // Our own mixer actions run in other tasks. A second source
            // of HDMI mode changes cannot be attributed to this service.
            if row.contains("alsa_decoder_hdmi_audiomode_get") {
                state = State::Empty;
            }
            continue;
        }
        if task <= 1 || t > end || t < last {
            return None;
        }
        last = t;
        if t <= after.max(started) {
            history = true;
            continue;
        }
        let op = row
            .split_once("alsa_decoder_")?
            .1
            .split_ascii_whitespace()
            .next()?;
        state = match op {
            "hdmi_audiomode_get"
                if history && row.contains(&port_key) && row.ends_with(&mode_key) =>
            {
                State::Mode(t, task)
            }
            "codec" if row.ends_with(&unsupported) => match state {
                State::Mode(mode, reader) if mode < t => State::Codec(mode, reader, t, task),
                _ => State::Empty,
            },
            "start" if row.ends_with(&failed) => match state {
                State::Codec(mode, reader, codec, decoder) if decoder == task && codec < t => {
                    State::Failed(Request {
                        pid,
                        started,
                        input,
                        slot,
                        code,
                        mode,
                        reader,
                        codec,
                        decoder,
                        failed: t,
                    })
                }
                _ => State::Empty,
            },
            // The measured LG traces include this between Mode and Codec.
            "drcmode"
                if matches!(state, State::Mode(..)) && row.contains(&format!("index {slot} ")) =>
            {
                state
            }
            _ => State::Empty,
        };
        history = true;
    }
    if let State::Failed(request) = state {
        Some(request)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // Retained C5 kernel events. The first core request is superseded
    // even though the second uses the same input, PID, codec and slot.
    const CORE: &str = "[   18.135106] alsadec      INF (03172:03387) alsa_decoder_stop        2474: alsa_decoder_stop index 1 .
[   18.360895] alsadec      NOT (03172:03570) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 1(NO_AUDIO) -> 4(DTS).
[   18.361987] alsadec      INF (03172:03386) alsa_decoder_drcmode     3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   18.362041] alsadec      ERR (03172:03386) alsa_decoder_codec       1910: codec 48 (DTS) is not suppported
[   18.362104] alsadec      ERR (03172:03386) alsa_decoder_start       2223: audio decoder codec is not setted, index 1 .
[   31.411292] alsadec      NOT (03172:03570) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 4(DTS) -> 1(NO_AUDIO).
[   31.486606] alsadec      ERR (03172:03385) alsa_decoder_stop        2392: audio decoder is not started, index 1 .
[   34.674822] alsadec      NOT (03172:03570) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 1(NO_AUDIO) -> 4(DTS).
[   34.675462] alsadec      INF (03172:03387) alsa_decoder_drcmode     3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   34.675516] alsadec      ERR (03172:03387) alsa_decoder_codec       1910: codec 48 (DTS) is not suppported
[   34.675543] alsadec      ERR (03172:03387) alsa_decoder_start       2223: audio decoder codec is not setted, index 1 .";
    const HD: &str = "[   18.509973] alsadec      INF (02214:02214) alsa_decoder_dolby_ottmode 4518: same dolby ottmode bOTTEnable 0, ATMOSLockingEnable 0 .
[   18.813832] alsadec      NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 1(NO_AUDIO) -> 202(DTS_HD).
[   18.814424] alsadec      INF (03172:03394) alsa_decoder_drcmode     3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   18.814469] alsadec      ERR (03172:03394) alsa_decoder_codec       1910: codec 51 (DTS_HD) is not suppported
[   18.814511] alsadec      ERR (03172:03394) alsa_decoder_start       2223: audio decoder codec is not setted, index 1 .";

    fn service() -> Value {
        json!({"extinput-integration.service":"MainPID=3172\nActiveEnterTimestampMonotonic=12000000"})
    }
    fn core(log: &str, after: u64, at: u64) -> Option<Request> {
        parse(log, after, at, &service(), 3, 1, 48)
    }
    #[test]
    fn same_slot_with_a_new_request_is_a_different_identity() {
        let prefix = |count| CORE.lines().take(count).collect::<Vec<_>>().join("\n");
        let before = core(&prefix(5), 0, 30_250_086).unwrap();
        assert_eq!(before.failed, 18_362_104);
        for count in 6..11 {
            assert!(core(&prefix(count), 0, 40_000_000).is_none());
        }
        let after = core(CORE, 31_411_292, 40_000_000).unwrap();
        assert_eq!(after.failed, 34_675_543);
        assert_ne!(after, before);
        assert_eq!(core(CORE, 0, 40_000_000), Some(after));
        assert_eq!(core(CORE, 34_674_822, 40_000_000), None);
    }
    #[test]
    fn no_age_cutoff_while_the_request_is_intact() {
        for seconds in [1, 13, 14, 18, 22, 30, 90, 600] {
            let r = parse(
                HD,
                0,
                18_814_511 + seconds * 1_000_000,
                &service(),
                3,
                1,
                51,
            )
            .unwrap();
            assert_eq!(
                (r.mode, r.codec, r.failed),
                (18_813_832, 18_814_469, 18_814_511)
            );
            assert_eq!(
                core(CORE, 0, 34_675_543 + seconds * 1_000_000)
                    .unwrap()
                    .failed,
                34_675_543
            );
        }
        // Truncating the ring can revoke eligibility even immediately.
        for n in 1..5 {
            let truncated = HD.lines().skip(n).collect::<Vec<_>>().join("\n");
            assert!(parse(&truncated, 0, 19_000_000, &service(), 3, 1, 51).is_none());
        }
    }
    #[test]
    fn refuse_gaps_unmatched_or_superseded_events() {
        let read = |text: &str| parse(text, 0, 46_000_000, &service(), 3, 1, 51);
        for (from, to) in [
            ("port 1", "port 2"),
            ("202(DTS_HD)", "4(DTS)"),
            ("codec 51", "codec 48"),
            ("index 1 .", "index 0 ."),
            ("03394) alsa_decoder_start", "03397) alsa_decoder_start"),
            ("03172:03606", "03000:03606"),
            ("18.814511", "18.814468"),
            ("18.814511", "50.814511"),
            ("18.814424", "bad"),
            ("alsa_decoder_drcmode", "alsa_decoder_disconnect"),
        ] {
            assert_ne!(HD.replace(from, to), HD);
            assert!(read(&HD.replace(from, to)).is_none(), "{from}");
        }
        for later in [
            "PM: suspend entry",
            "messages dropped",
            "callbacks suppressed",
            "(03172:03391) alsa_decoder_codec new request",
            "(03172:03391) alsa_decoder_start new request",
            "(03172:03391) alsa_decoder_stop index 1 .",
            "(03172:03391) alsa_decoder_close index 1 .",
            "(03172:03391) alsa_decoder_connect index 1 .",
            "(03172:03391) alsa_decoder_hdmi_audiomode_get port 1 -> 1(NO_AUDIO).",
        ] {
            assert!(
                read(&format!("{HD}\n[40.100000] {later}")).is_none(),
                "{later}"
            );
        }
        for (pid, at) in [(3172, 19_000_000), (3333, 12_000_000)] {
            let s = json!({"extinput-integration.service":format!("MainPID={pid}\nActiveEnterTimestampMonotonic={at}")});
            assert!(parse(HD, 0, 46_000_000, &s, 3, 1, 51).is_none());
        }
    }
    #[test]
    fn binding_uses_the_selected_input_and_decoder() {
        for port in 1..=4 {
            for slot in 0..=1 {
                let log = HD
                    .replace("port 1", &format!("port {}", 4 - port))
                    .replace("index 1", &format!("index {slot}"));
                let req = parse(&log, 0, 40_000_000, &service(), port, slot, 51).unwrap();
                assert_eq!(req.slot, slot);
                assert!(parse(&log, 0, 40_000_000, &service(), port, 1 - slot, 51).is_none());
                assert!(parse(&log, 0, 40_000_000, &service(), port % 4 + 1, slot, 51).is_none());
            }
        }
    }
}
