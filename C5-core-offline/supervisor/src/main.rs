//! One JSON object per line, one response. No paths, shell commands or
//! arbitrary settings are accepted. The independent release owner outlives
//! this process. EOF, timeout, malformed observations and stop are terminal.
#![forbid(unsafe_code)]
mod arc;
mod device;
mod earc;
mod output;
mod repair;
#[cfg(test)]
mod tests;
use serde::Deserialize;
use serde_json::json;
use std::collections::BTreeMap;
use std::io::{self, BufRead, Read, Write};
use std::time::Instant;

type Decision = serde_json::Value;
type Result<T> = std::result::Result<T, &'static str>;
fn check(b: bool, error: &'static str) -> Result<()> {
    if b {
        Ok(())
    } else {
        Err(error)
    }
}
type Stats = BTreeMap<String, u64>;
#[derive(Deserialize, Clone, Copy, PartialEq)]
#[serde(rename_all = "lowercase")]
enum Mode {
    Arc,
    Earc,
}
#[derive(Deserialize)]
struct Input {
    at: u64,
    owner: u64,
    #[serde(flatten)]
    event: Event,
}
#[derive(Deserialize)]
#[serde(tag = "op", rename_all = "snake_case", deny_unknown_fields)]
enum Event {
    Open {
        mode: Mode,
        window: u64,
    },
    Plan {
        link: arc::Link,
    },
    Readback {
        link: arc::Link,
    },
    Change {
        to: u8,
    },
    Frame {
        frame: Box<arc::Frame>,
    },
    Stats {
        stats: Stats,
    },
    Verify {
        log: Vec<String>,
    },
    Menu {
        since: u64,
        issued: u64,
        reply: u64,
        retried: bool,
    },
    Route {
        route: earc::Route,
    },
    Arm {
        window: earc::Arm,
    },
    Candidate {
        route: earc::Route,
        observed: Option<u64>,
    },
    Repair {
        check: repair::Check,
        current: u64,
    },
    Confirm {
        route: earc::Route,
    },
    Proof {
        start: u64,
        codec: String,
        slot: usize,
        log: Vec<String>,
    },
    Close,
}
struct Session {
    owner: u64,
    mode: Mode,
    last: u64,
    window: u64,
    counts: [u64; 5],
    seen: bool,
    a: arc::Arc,
    e: earc::Earc,
    repair: repair::Repair,
}
impl Session {
    fn stats(&mut self, s: Stats) -> Result<Decision> {
        for (name, expected) in [
            ("mode", 7),
            ("selftest_passed", 1),
            ("gate_open", 1),
            ("gate_opened_by_us", 1),
            ("probe_registered", 1),
            ("input_probes_registered", 2),
            ("hd_probes_registered", 2),
            ("mute_registered", 1),
            ("app_route", 0),
            ("app_overrides", 0),
            ("mix_clears", 0),
            ("format_changes", 0),
        ] {
            check(s.get(name) == Some(&expected), "driver scope")?;
        }
        let mut counts = [0; 5];
        for (i, k) in [
            "input_starts",
            "hd_status_accepts",
            "calls_matched",
            "mute_fixes",
            "hd_name_fixes",
        ]
        .iter()
        .enumerate()
        {
            counts[i] = *s.get(*k).ok_or("missing counter")?;
            check(counts[i] >= self.counts[i], "counter regressed")?;
            if self.mode == Mode::Arc {
                check(
                    counts[i] - self.counts[i] <= [1, 1, 5, 8, 0][i],
                    "ARC counter jump",
                )?
            }
        }
        if self.mode == Mode::Arc {
            check(
                counts[0] <= 4
                    && counts[1] <= 2
                    && counts[1] <= counts[0]
                    && (!self.a.away || counts[1] == self.counts[1]),
                "unexpected ARC status",
            )?;
        }
        self.counts = counts;
        self.seen = true;
        Ok(json!({"action":"watch"}))
    }
    fn step(&mut self, i: Input) -> Result<Decision> {
        check(
            i.owner == self.owner && i.at >= self.last,
            "driver identity or time",
        )?;
        self.last = i.at;
        let arc = self.mode == Mode::Arc;
        check(
            !arc || i.at - self.window < 32_000_000,
            "ARC release margin",
        )?;
        let count = self.counts[1];
        match i.event {
            Event::Stats { stats } => self.stats(stats),
            Event::Plan { link } if arc && self.seen => self.a.plan(link),
            Event::Readback { link } if arc => self.a.readback(link, i.at, count),
            Event::Frame { frame } if arc => self.a.frame(*frame, self.owner, i.at),
            Event::Change { to } if arc => self.a.change(to, i.at, count),
            Event::Verify { log } if arc => self.a.verify(i.at, count, &log),
            Event::Menu {
                since,
                issued,
                reply,
                retried,
            } if !arc => self.e.menu(since, issued, reply, i.at, retried),
            Event::Route { route } if !arc => self.e.route(i.at, route),
            Event::Arm { window } if !arc => self.e.arm(i.at, window),
            Event::Candidate { route, observed } if !arc => {
                let at = observed.unwrap_or(i.at);
                check(
                    at <= i.at && i.at - at < 1_300_000,
                    "stale early observation",
                )?;
                self.e.candidate(at, route)
            }
            Event::Repair {
                check: proposal,
                current,
            } if !arc && !self.e.pending() => self.repair.plan(i.at, current, proposal),
            Event::Confirm { route } if !arc => self.e.confirm(i.at, route),
            Event::Proof {
                start,
                codec,
                slot,
                log,
            } if !arc => self.e.proof(start, i.at, codec, slot, &log),
            Event::Close => {
                check(
                    if arc {
                        self.a.verified && self.a.ready
                    } else {
                        !self.e.pending() && !self.repair.pending()
                    },
                    "incomplete stream",
                )?;
                Ok(json!({"action":"release"}))
            }
            _ => Err("event out of scope"),
        }
    }
}
fn dispatch(session: &mut Option<Session>, i: Input) -> Result<Decision> {
    if let Event::Open { mode, window } = i.event {
        check(
            session.is_none() && i.owner != 0 && i.at >= window && i.at - window < 5_000_000,
            "invalid start",
        )?;
        *session = Some(Session {
            mode,
            owner: i.owner,
            last: i.at,
            window,
            counts: [0; 5],
            seen: false,
            a: Default::default(),
            e: Default::default(),
            repair: Default::default(),
        });
        return Ok(json!({"action":"opened","version":1}));
    }
    let closing = matches!(i.event, Event::Close);
    let answer = session.as_mut().ok_or("no session")?.step(i)?;
    if closing {
        *session = None
    }
    Ok(answer)
}

fn messages() -> io::Result<std::sync::mpsc::Receiver<io::Result<Vec<u8>>>> {
    // One bounded message at a time. A partial line cannot block the owner
    // past the receive deadline, even if stdin remains open indefinitely.
    let (sender, reader) = std::sync::mpsc::sync_channel(0);
    std::thread::Builder::new()
        .name("audio-input".into())
        .stack_size(256 * 1024)
        .spawn(move || {
            let mut input = io::stdin().lock();
            loop {
                let mut buf = Vec::new();
                let n = Read::by_ref(&mut input)
                    .take(196_609)
                    .read_until(b'\n', &mut buf);
                match n {
                    Ok(0) => break,
                    Ok(1..=196_608) if buf.ends_with(b"\n") => {
                        if sender.send(Ok(buf)).is_err() {
                            break;
                        }
                    }
                    other => {
                        let _ = sender.send(Err(other
                            .err()
                            .unwrap_or_else(|| io::ErrorKind::InvalidData.into())));
                        break;
                    }
                }
            }
        })?;
    Ok(reader)
}

fn run(live: bool) -> io::Result<()> {
    use std::sync::mpsc::RecvTimeoutError;
    let reader = messages()?;
    let mut out = io::stdout().lock();
    let mut session = None;
    let started = Instant::now();
    let mut origin = None;
    loop {
        let buf = match reader.recv_timeout(std::time::Duration::from_secs(12)) {
            Ok(msg) => msg?,
            Err(RecvTimeoutError::Disconnected) if !live && session.is_none() => return Ok(()),
            Err(RecvTimeoutError::Timeout) => return Err(io::ErrorKind::TimedOut.into()),
            Err(RecvTimeoutError::Disconnected) => return Err(io::ErrorKind::UnexpectedEof.into()),
        };
        let res = (|| {
            let i: Input = serde_json::from_slice(&buf).map_err(|_| "invalid message")?;
            if live {
                let elapsed = started.elapsed().as_micros() as u64;
                let (base, t0) = *origin.get_or_insert((i.at, elapsed));
                check(
                    i.at >= base && (i.at - base).abs_diff(elapsed - t0) < 500_000,
                    "live clock drift",
                )?;
            }
            dispatch(&mut session, i)
        })();
        let fail = res.is_err();
        if fail {
            session = None
        }
        let reply = res.unwrap_or_else(|why| json!({"action":"stop","reason":why}));
        writeln!(out, "{reply}")?;
        if live {
            out.flush()?;
            if fail || session.is_none() {
                return Ok(());
            }
        }
    }
}
fn main() -> io::Result<()> {
    if std::env::args_os().len() == 1 {
        return device::homebrew_start().map_err(io::Error::other);
    }
    match std::env::args().nth(1).as_deref() {
        Some("--live") if cfg!(feature = "lab") => run(true),
        Some("--replay") => run(false),
        Some(mode)
            if mode == "--c5-app" || (cfg!(feature = "lab") && mode.starts_with("--c5-")) =>
        {
            device::run(mode).map_err(io::Error::other)
        }
        _ => Err(io::ErrorKind::InvalidInput.into()),
    }
}
