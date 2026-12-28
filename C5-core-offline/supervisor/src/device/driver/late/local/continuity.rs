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
    // Part of the independently reconstructed ticket, never a launch hint.
    pub(super) pcm_stop: Option<u64>,
    // A resumed stream must supply a new decoder request after a
    // matching Stop and verified removal. Never reuse a prior failure.
    resumed: Option<Restart>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
struct Restart {
    previous_failure: u64,
    stop: u64,
    requested: u64,
}

// The parser alone can never authorize reusing the HDMI mode. Only the
// controller that finished playback verification and received the owner's
// successful retirement acknowledgement can carry this across standby.
#[cfg(test)]
#[derive(Clone, Copy, Default)]
pub(super) struct Checkpoint {
    pub(super) released: u64,
    pub(super) verified: Option<(Request, u64)>,
}
#[cfg(test)]
impl Checkpoint {
    pub(super) fn permits(self, current: Request, boundary: u64) -> bool {
        let Some(restart) = current.resumed else {
            return current.mode > boundary.max(self.released);
        };
        let Some((prior, resident)) = self.verified else {
            return false;
        };
        boundary == self.released
            && prior.pid == current.pid
            && prior.started == current.started
            && prior.input == current.input
            && prior.slot == current.slot
            && prior.code == current.code
            && prior.mode == current.mode
            && prior.reader == current.reader
            && prior.failed == restart.previous_failure
            && prior.failed < resident
            && resident < restart.stop
            && restart.stop < self.released
            && self.released < restart.requested
            && restart.requested < current.codec
            && current.codec < current.failed
    }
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
    Accepted(Request, u64),
    Stopped(Request, u64),
    Restored(Request, u64, u64),
    Unloaded(Request, u64, u64),
    Resuming(Request, u64, u64, u32),
    Retry(Request),
}

// During Active Standby the same HDMI mode can span two independent
// decoder starts. Only the original accepted output, followed by LG
// stopping that slot and this driver's restoration pair, can carry the
// mode across a Stop. Nothing in this sequence authorizes a retry alone.
fn route_event(state: State, event: &str, t: u64) -> State {
    match state {
        State::Failed(r)
            if t > r.failed
                && event.starts_with("hd status codec=")
                && event.starts_with(&format!(
                    "hd status codec={} output-type=3 matched=1 ",
                    if r.code == 48 { 5 } else { 7 }
                ))
                && event.contains(&format!("adec{}-codec={} started=1 ", r.slot, r.code))
                && event.ends_with(&format!("decoder={}: accepted", r.slot)) =>
        {
            State::Accepted(r, t)
        }
        // Driver diagnostics can repeat and arrive in either order.
        // These are only observations of the stopped slot. They never
        // advance the state or substitute for actual removal.
        State::Stopped(r, stop)
            if t > stop
                && ((event.starts_with(&format!("pass nomatch index={} ", r.slot))
                    && event.contains(&format!(
                        " adec{}-codec={} open=1 started=0 ",
                        r.slot, r.code
                    )))
                    || (event.starts_with("hd status codec=0 output-type=3 matched=-1 ")
                        && event.matches(" started=0 ").count() == 2
                        && event.contains(&format!(
                            " adec{}-codec={} started=0 ",
                            r.slot, r.code
                        ))
                        && event.ends_with("decoder=-1: stock"))
                    || (event.starts_with("hd name codec=0 ")
                        && event.ends_with("matched=-1: stock"))) =>
        {
            state
        }
        State::Stopped(r, stop)
            if t > stop && event.starts_with("DTS gate restored result=0 words now ") =>
        {
            State::Restored(r, stop, t)
        }
        State::Restored(r, stop, restored) if t > restored && event == "unloaded" => {
            State::Unloaded(r, stop, t)
        }
        State::Stopped(..)
        | State::Restored(..)
        | State::Unloaded(..)
        | State::Resuming(..)
        | State::Retry(..) => State::Empty,
        State::Accepted(..) if event == "unloaded" || event.starts_with("hd status codec=") => {
            State::Empty
        }
        _ => state,
    }
}

// LG can leave the pipeline flag set when it replaces PCM with HD audio.
// Bind that exception to a successful PCM Start and Stop on this same
// decoder. The PCM history can predate the listener's last non-DTS poll.
// It must still belong to this service generation. Losing it revokes the
// exception without granting any eligibility to an older HD request.
fn previous_pcm(log: &str, req: &Request) -> Option<u64> {
    enum Pcm {
        Empty,
        Parked,
        Reopening(u32),
        Configured(u32),
        Mode,
        Codec(u32),
        Starting(u32),
        Playing,
        Ending,
        Stopped(u64),
        Default(u64),
    }
    use Pcm::*;
    let port = format!("hdmi audio type is changed, port {} type ", req.input);
    let slot = req.slot;
    let index = format!("index {slot} ");
    let mut state = Empty;
    for row in log.lines() {
        if gap(row) {
            state = Empty;
            continue;
        }
        let Some((_, rest)) = row.split_once("alsa_decoder_") else {
            continue;
        };
        let t = crate::output::stamp(row)?;
        if t <= req.started {
            continue;
        }
        let (pid, task) = evidence::caller(row)?;
        let op = rest.split_ascii_whitespace().next()?;
        if pid != req.pid {
            if matches!(
                op,
                "hdmi_audiomode_get"
                    | "codec"
                    | "start"
                    | "stop"
                    | "close"
                    | "connect"
                    | "disconnect"
            ) {
                state = Empty;
            }
            continue;
        }
        let mode = |change: &str| {
            op == "hdmi_audiomode_get"
                && task == req.reader
                && row
                    .strip_suffix(change)
                    .is_some_and(|prefix| prefix.ends_with(&port))
        };
        if t >= req.mode {
            return match state {
                Stopped(stop)
                    if stop < t && t == req.mode && mode("1(NO_AUDIO) -> 202(DTS_HD).") =>
                {
                    Some(stop)
                }
                _ => None,
            };
        }
        state = match state {
            _ if mode("1(NO_AUDIO) -> 2(PCM).") => Mode,
            // LG dispatches Stop separately. Its worker can differ from
            // Start's, but the process, slot and HDMI reader must match.
            Ending
                if op == "stop"
                    && row.ends_with(&format!(": alsa_decoder_stop index {slot} .")) =>
            {
                Stopped(t)
            }
            // Opening the management app can stop this decoder while
            // LG retains PCM mode. Returning to HDMI then starts PCM
            // without another NO_AUDIO -> PCM notification. Require the
            // service's own Stop, both configuration steps, a complete
            // PCM Start and a matching Stop on that same decoder. The
            // subsequent two HDMI mode events still bind port and reader.
            _ if task == req.pid
                && op == "stop"
                && row.ends_with(&format!(": alsa_decoder_stop index {slot} .")) =>
            {
                Parked
            }
            Parked if op == "drcmode" && task != req.pid && row.contains(&index) => Reopening(task),
            Reopening(id) if task == id && op == "dmxmode" && row.contains(&index) => {
                Configured(id)
            }
            Configured(id)
                if task == id
                    && op == "codec"
                    && row.ends_with(&format!(
                        ": alsa_decoder_codec index {slot} codec 1 (PCM) ."
                    )) =>
            {
                Codec(id)
            }
            Mode if matches!(op, "drcmode" | "dmxmode") && row.contains(&index) => Mode,
            Mode if op == "codec"
                && row.ends_with(&format!(
                    ": alsa_decoder_codec index {slot} codec 1 (PCM) ."
                )) =>
            {
                Codec(task)
            }
            Codec(id)
                if op == "start"
                    && task == id
                    && row.ends_with(&format!(": dec{slot} is starting..")) =>
            {
                Starting(id)
            }
            Starting(id)
                if op == "start"
                    && task == id
                    && row.ends_with(&format!(": decoder_start index {slot} .")) =>
            {
                Playing
            }
            Playing if mode("2(PCM) -> 1(NO_AUDIO).") => Ending,
            Stopped(at) if mode("1(NO_AUDIO) -> 6(DEFAULT).") => Default(at),
            Default(at) if mode("6(DEFAULT) -> 1(NO_AUDIO).") => Stopped(at),
            _ => Empty,
        };
    }
    None
}

fn gap(row: &str) -> bool {
    [
        "messages dropped",
        "callbacks suppressed",
        "messages suppressed",
        "PM: suspend",
        "PM: resume",
        "Restarting tasks",
    ]
    .iter()
    .any(|s| row.contains(s))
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
        if gap(row) {
            state = State::Empty;
            history = false;
            continue;
        }
        let time = crate::output::stamp(row);
        if let Some((_, event)) = row.split_once("earc_route: ") {
            let t = time?;
            if t > end {
                return None;
            }
            state = route_event(state, event.trim(), t);
            history = true;
            continue;
        }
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
        if t <= started {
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
                State::Resuming(mut r, stop, at, thread) if thread == task && at < t => {
                    r.resumed = Some(Restart {
                        previous_failure: r.failed,
                        stop,
                        requested: at,
                    });
                    r.codec = t;
                    r.decoder = task;
                    State::Retry(r)
                }
                _ => State::Empty,
            },
            "stop"
                if task == pid && row.ends_with(&format!(": alsa_decoder_stop index {slot} .")) =>
            {
                match state {
                    State::Accepted(r, accepted) if t > accepted => State::Stopped(r, t),
                    _ => State::Empty,
                }
            }
            "drcmode"
                if matches!(state, State::Unloaded(..))
                    && row.contains(&format!("index {slot} ")) =>
            {
                match state {
                    State::Unloaded(r, stop, at) if t > at => State::Resuming(r, stop, t, task),
                    _ => State::Empty,
                }
            }
            "start" if row.ends_with(&failed) => match state {
                State::Retry(mut r) if r.decoder == task && t > r.codec => {
                    r.failed = t;
                    State::Failed(r)
                }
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
                        pcm_stop: None,
                        resumed: None,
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
    if let State::Failed(mut request) | State::Accepted(mut request, _) = state {
        if request.resumed.map_or(request.mode, |r| r.requested) <= after {
            return None;
        }
        if request.code == 51 {
            request.pcm_stop = previous_pcm(log, &request);
        }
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
    fn active_standby_drains_the_stopped_slot_before_restoring_the_gate() {
        let events = "[   53.054572] earc_route: hd status codec=5 output-type=3 matched=1 adec0-codec=0 started=0 adec1-codec=48 started=1 decoder=1: accepted
[   53.055342] earc_route: hd name codec=5 entries=6 matched=1: stock
[   71.905829] alsadec INF (03172:03172) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .
[   71.915388] earc_route: pass nomatch index=1 desc=1 mask=0x20 adec1-codec=48 open=1 started=0 codec-arg=0 bypass-arg=0
[   71.927783] earc_route: hd status codec=0 output-type=3 matched=-1 adec0-codec=0 started=0 adec1-codec=48 started=0 decoder=-1: stock
[   71.928584] earc_route: hd name codec=0 entries=6 matched=-1: stock
[   77.317991] earc_route: DTS gate restored result=0 words now original
[   77.365969] earc_route: unloaded
[   87.897009] alsadec INF (02214:02214) alsa_decoder_dolby_ottmode 4518: same dolby ottmode bOTTEnable 0, ATMOSLockingEnable 0 .
[   87.957603] alsadec INF (03172:03386) alsa_decoder_drcmode 3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   87.957655] alsadec ERR (03172:03386) alsa_decoder_codec 1910: codec 48 (DTS) is not suppported
[   87.957683] alsadec ERR (03172:03386) alsa_decoder_start 2223: audio decoder codec is not setted, index 1 .";
        let read = |s: &str| core(&format!("{CORE}\n{s}"), 77_432_052, 95_000_000);
        let req = read(events).unwrap();
        assert_eq!(req.failed, 87_957_683);
        assert_eq!(req.resumed.unwrap().requested, 87_957_603);
        let prior = core(CORE, 0, 43_000_000).unwrap();
        let released = 77_432_052;
        let checkpoint = Checkpoint {
            released,
            verified: Some((prior, 55_265_027)),
        };
        assert!(checkpoint.permits(req, released));
        assert!(!Checkpoint::default().permits(req, 0));
        assert!(!checkpoint.permits(req, released + 1));
        assert!(!checkpoint.permits(prior, released));
        for i in [vec![], vec![5, 4, 3], vec![3, 4, 3, 3, 5], vec![3, 3, 3, 3]] {
            let lines: Vec<_> = events.lines().collect();
            let repeated = i.into_iter().map(|n: usize| lines[n]).collect::<Vec<_>>();
            let sample = format!(
                "{}\n{}\n{}",
                lines[..3].join("\n"),
                repeated.join("\n"),
                lines[6..].join("\n")
            );
            assert_eq!(read(&sample), Some(req));
        }
        for bad in [
            events.replace("nomatch index=1", "nomatch index=0"),
            events.replace("open=1 started=0", "open=1 started=1"),
            events.replace("codec=48 started=0", "codec=51 started=0"),
            events.replace("hd name codec=0", "hd name codec=7"),
            events.replace("71.927783", "71.905829"),
            events.replace("adec0-codec=0 started=0", "adec0-codec=0 started=1"),
            events.replace("earc_route: hd status codec=0", "earc_route: unrelated"),
            events.replace(
                "earc_route: hd name codec=0",
                "alsadec INF (03172:03172) alsa_decoder_close",
            ),
        ] {
            assert!(read(&bad).is_none(), "{bad}");
        }
    }
    #[test]
    fn same_format_on_wake_needs_a_verified_stop_and_fresh_rejection() {
        let events = "[   23.758664] earc_route: hd status codec=7 output-type=3 matched=1 adec0-codec=0 started=0 adec1-codec=51 started=1 decoder=1: accepted
[   63.982648] alsadec INF (03172:03172) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .
[   68.154499] earc_route: DTS gate restored result=0 words now original
[   68.202487] earc_route: unloaded
[   79.995928] alsadec INF (03172:03382) alsa_decoder_drcmode 3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   79.996795] alsadec ERR (03172:03382) alsa_decoder_codec 1910: codec 51 (DTS_HD) is not suppported
[   79.996857] alsadec ERR (03172:03382) alsa_decoder_start 2223: audio decoder codec is not setted, index 1 .";
        let read = |s: &str, after| {
            parse(
                &format!("{HD}\n{s}"),
                after,
                85_000_000,
                &service(),
                3,
                1,
                51,
            )
        };
        let r = read(events, 68_300_000).unwrap();
        assert_eq!(r.failed, 79_996_857);
        assert_eq!(read(events, 0), Some(r));
        assert!(read(events, 79_995_928).is_none());
        let prior = parse(HD, 0, 21_000_000, &service(), 3, 1, 51).unwrap();
        let released = 68_300_000;
        let checkpoint = Checkpoint {
            verified: Some((prior, 25_000_000)),
            released,
        };
        assert!(checkpoint.permits(r, released));
        assert!(!Checkpoint::default().permits(r, 0));
        for p in [
            Request { input: 2, ..prior },
            Request { pid: 101, ..prior },
            Request { slot: 0, ..prior },
            Request { code: 48, ..prior },
            Request {
                failed: prior.failed + 1,
                ..prior
            },
            Request {
                started: prior.started + 1,
                ..prior
            },
            Request {
                mode: prior.mode + 1,
                ..prior
            },
            Request {
                reader: prior.reader + 1,
                ..prior
            },
        ] {
            assert!(!Checkpoint {
                verified: Some((p, 25_000_000)),
                released
            }
            .permits(r, released));
        }
        for (done, release) in [
            (64_000_000, released),
            (25_000_000, 63_000_000),
            (25_000_000, 80_000_000),
        ] {
            assert!(!Checkpoint {
                verified: Some((prior, done)),
                released: release
            }
            .permits(r, release));
        }
        for i in 0..7 {
            let bad = events
                .lines()
                .enumerate()
                .filter_map(|(n, line)| (n != i).then_some(line))
                .collect::<Vec<_>>()
                .join("\n");
            assert!(read(&bad, 68_300_000).is_none(), "{i}");
        }
        for bad in [
            events.replace("adec1-codec=51","adec1-codec=48"),
            events.replace("decoder=1: accepted","decoder=0: accepted"),
            events.replace("stop index 1","stop index 0"),
            events.replace("03172:03172","03172:03176"),
            events.replace("result=0","result=-1"),
            events.replace("03382) alsa_decoder_start","03383) alsa_decoder_start"),
            events.replace("earc_route: unloaded","messages dropped"),
            format!("{events}\n[81.000000] alsadec INF (03172:03172) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .")
        ] { assert!(read(&bad,68_300_000).is_none()); }
    }
    #[test]
    fn hd_pipeline_requires_matching_pcm_start_and_stop() {
        let pcm = "[   15.922819] alsadec NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 1(NO_AUDIO) -> 2(PCM).
[   15.923295] alsadec INF (03172:03409) alsa_decoder_drcmode 3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   15.923330] alsadec INF (03172:03409) alsa_decoder_dmxmode 3540: alsa_decoder_dmxmode index 1 downmix_mode 1 (LTRT) .
[   15.924098] alsadec INF (03172:03409) alsa_decoder_codec 1943: alsa_decoder_codec index 1 codec 1 (PCM) .
[   15.924128] alsadec INF (03172:03409) alsa_decoder_start 2233: dec1 is starting..
[   15.924928] alsadec INF (03172:03409) alsa_decoder_start 2317: decoder_start index 1 .
[   18.046307] alsadec NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 2(PCM) -> 1(NO_AUDIO).
[   18.049139] alsadec INF (03172:03410) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .
[   18.296887] alsadec NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 1(NO_AUDIO) -> 6(DEFAULT).
[   18.347089] alsadec NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 6(DEFAULT) -> 1(NO_AUDIO).";
        let read = |s: &str| {
            parse(
                &format!("{s}\n{HD}"),
                18_600_000,
                60_000_000,
                &service(),
                3,
                1,
                51,
            )
            .unwrap()
        };
        let qualified = read(pcm);
        assert_eq!(qualified.pcm_stop, Some(18_049_139));
        assert_eq!(
            qualified,
            read(&pcm.lines().take(8).collect::<Vec<_>>().join("\n"))
        );
        for bad in [
            String::new(),
            pcm.replace("port 1", "port 0"),
            pcm.replace("03606", "03607"),
            pcm.replace("03172", "03173"),
            pcm.replace("index 1", "index 0"),
            pcm.replace("codec 1 (PCM)", "codec 2 (AAC)"),
            pcm.replace("03409) alsa_decoder_start", "03410) alsa_decoder_start"),
            pcm.replace("decoder_start index 1", "decoder_start index 0"),
            pcm.replace("decoder_stop index 1", "decoder_stop index 0"),
            format!("{pcm}\n[   18.351200] messages dropped"),
            format!("{pcm}\n[   18.351201] alsadec INF (03172:03410) alsa_decoder_close index 1 ."),
        ] {
            let req = read(&bad);
            assert_eq!(req.pcm_stop, None, "{bad}");
            assert_ne!(req, qualified);
        }
    }
    #[test]
    fn retained_pcm_mode_needs_complete_reopen_and_matching_hd_handoff() {
        // C5 returning from the management panel. The first HDMI
        // notification is the end of PCM, not its start.
        let pcm = "[   13.290796] alsadec INF (03172:03172) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .
[   15.987573] alsadec INF (03172:03406) alsa_decoder_drcmode 3361: alsa_decoder_drcmode index 1 dolby_drcmode 0 (LINE) .
[   15.987609] alsadec INF (03172:03406) alsa_decoder_dmxmode 3540: alsa_decoder_dmxmode index 1 downmix_mode 1 (LTRT) .
[   15.988999] alsadec INF (03172:03406) alsa_decoder_codec 1943: alsa_decoder_codec index 1 codec 1 (PCM) .
[   15.989074] alsadec INF (03172:03406) alsa_decoder_start 2233: dec1 is starting..
[   15.990472] alsadec INF (03172:03406) alsa_decoder_start 2317: decoder_start index 1 .
[   18.071529] alsadec NOT (03172:03606) alsa_decoder_hdmi_audiomode_get 3059: hdmi audio type is changed, port 1 type 2(PCM) -> 1(NO_AUDIO).
[   18.074868] alsadec INF (03172:03406) alsa_decoder_stop 2474: alsa_decoder_stop index 1 .";
        let read = |s: &str| {
            parse(
                &format!("{s}\n{HD}"),
                18_600_000,
                60_000_000,
                &service(),
                3,
                1,
                51,
            )
            .and_then(|r| r.pcm_stop)
        };
        assert_eq!(read(pcm), Some(18_074_868));
        let other = pcm.replace("03406) alsa_decoder_stop", "03408) alsa_decoder_stop");
        assert_eq!(read(&other), read(pcm));
        for i in 0..pcm.lines().count() {
            let incomplete = pcm
                .lines()
                .enumerate()
                .filter_map(|(j, l)| (i != j).then_some(l))
                .collect::<Vec<_>>()
                .join("\n");
            assert_eq!(read(&incomplete), None, "missing event {i}");
        }
        for bad in [
            pcm.replace("03172:03172", "03172:03406"),
            pcm.replace("13.290796", "11.290796"),
            pcm.replace("port 1", "port 0"),
            pcm.replace("03606", "03607"),
            pcm.replace("codec 1 (PCM)", "codec 2 (AAC)"),
            pcm.replace("03406) alsa_decoder_dmx", "03407) alsa_decoder_dmx"),
            pcm.replace("dmxmode index 1", "dmxmode index 0"),
            other.replace("03172:03408", "03173:03408"),
            other.replace(
                "03408) alsa_decoder_stop 2474: alsa_decoder_stop index 1",
                "03408) alsa_decoder_stop 2474: alsa_decoder_stop index 0",
            ),
            pcm.replace("03406) alsa_decoder_start", "03407) alsa_decoder_start"),
            pcm.replace("decoder_start index 1", "decoder_start index 0"),
            pcm.replace(
                "[   15.988999]",
                "[   15.988000] messages dropped\n[   15.988999]",
            ),
        ] {
            assert_eq!(read(&bad), None, "{bad}");
        }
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
