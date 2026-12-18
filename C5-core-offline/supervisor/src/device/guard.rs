//! A self-spawned watchdog owns recovery. No settings are accepted from the
//! laptop or the listener. A worker can request an earlier release, never
//! increase the hard limit. A stalled stdin reader cannot delay expiry.
use super::*;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{sync_channel, Receiver};

fn receive(r: impl Read + Send + 'static) -> Result<Receiver<String>> {
    let (tx, rx) = sync_channel(1);
    std::thread::Builder::new()
        .stack_size(192 * 1024)
        .spawn(move || {
            let mut r = BufReader::new(r);
            loop {
                let mut line = String::new();
                if !matches!(
                    Read::by_ref(&mut r).take(1025).read_line(&mut line),
                    Ok(1..=1024)
                ) || !line.ends_with('\n')
                {
                    break;
                }
                line.pop();
                if tx.send(line).is_err() {
                    break;
                }
            }
        })
        .map_err(|_| "watchdog input thread")?;
    Ok(rx)
}
pub(super) struct Guard {
    p: Child,
    tx: Option<ChildStdin>,
    rx: Receiver<String>,
}
impl Guard {
    pub fn start(mode: &str) -> Result<Self> {
        let exe = std::env::current_exe().map_err(|_| "worker image")?;
        let mut p = Command::new(exe)
            .arg(mode)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|_| "start guard")?;
        let rx = receive(p.stdout.take().ok_or("guard stdout")?)?;
        let tx = p.stdin.take();
        let mut g = Self { p, tx, rx };
        g.expect("ready", 9500)?;
        Ok(g)
    }
    fn expect(&mut self, label: &str, ms: u64) -> Result<()> {
        let m = self
            .rx
            .recv_timeout(Duration::from_millis(ms))
            .map_err(|_| "guard timeout")?;
        check(m == label, "guard reply")
    }
    pub fn send(&mut self, line: &str) -> Result<()> {
        let out = self.tx.as_mut().ok_or("no watchdog")?;
        writeln!(out, "{line}").map_err(|_| "guard pipe")
    }
    pub fn finish(mut self, line: &str) -> Result<()> {
        let _ = self.send("release");
        self.tx.take();
        self.expect(line, 67000)?;
        check(
            self.p.wait().map_err(|_| "guard wait")?.success(),
            "watchdog refused release",
        )
    }
}
fn say(s: &str) -> Result<()> {
    writeln!(std::io::stdout().lock(), "{s}").map_err(|_| "watchdog stdout")
}
fn await_release(rx: &Receiver<String>, start: u64, hard: u64, period: u64) -> &'static str {
    let mut deadline = start + period;
    loop {
        let t = now();
        if t >= hard {
            return "hard";
        }
        if t >= deadline {
            return "expired";
        }
        match rx.recv_timeout(Duration::from_micros(hard.min(deadline) - t)) {
            Ok(x) if x == "release" => return "release",
            Ok(x) if x == "tick" && now() < deadline && now() < hard => deadline = now() + period,
            Ok(_) => return "invalid",
            Err(std::sync::mpsc::RecvTimeoutError::Disconnected) => return "lost",
            Err(_) => continue,
        }
    }
}
pub(super) fn dry_guard() -> Result<()> {
    let rx = receive(std::io::stdin())?;
    say("ready")?;
    let t = now();
    let answer = await_release(&rx, t, t + 850_000, 320_000);
    say(answer)
}
pub(super) fn rehearse() -> Result<()> {
    let mut outcomes = Vec::new();
    for reason in ["release", "lost", "expired", "invalid", "hard"] {
        let mut g = Guard::start("--c5-dry-guard")?;
        let start = now();
        if reason == "release" {
            g.finish("release")?;
            outcomes.push(json!([reason, now() - start]));
            continue;
        }
        match reason {
            "lost" => drop(g.tx.take()),
            "expired" => g.send("tick")?,
            "hard" => {
                for _ in 0..7 {
                    g.send("tick")?;
                    sleep(110)
                }
            }
            "invalid" => g.send("bad")?,
            _ => g.send("release")?,
        }
        g.expect(reason, 2500)?;
        check(
            g.p.wait().map_err(|_| "guard wait")?.success(),
            "guard process",
        )?;
        outcomes.push(json!([reason, now() - start]));
    }
    report(&json!({"recovery":outcomes}))
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn incomplete_lines_do_not_arm() {
        let rx = receive(&b"tick"[..]).unwrap();
        assert!(rx.recv_timeout(Duration::from_secs(1)).is_err());
    }
    #[test]
    fn deadline_beats_queued_tick() {
        let (tx, rx) = sync_channel(1);
        tx.send("tick".to_string()).unwrap();
        assert_eq!(await_release(&rx, now(), now(), 5_000_000), "hard");
    }
}
