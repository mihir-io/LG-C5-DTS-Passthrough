//! A self-spawned watchdog owns recovery. No settings are accepted from the
//! laptop or the listener. A worker can request an earlier release, never
//! increase the hard limit. A stalled stdin reader cannot delay expiry.
use super::*;
use std::io::{BufRead, BufReader, Read, Write};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{sync_channel, Receiver};

pub(super) fn receive(r: impl Read + Send + 'static) -> Result<Receiver<String>> {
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
        // The RAM launcher can unlink the worker as soon as its controller
        // exits. A surviving model guard still needs to spawn the setting
        // guard for LG's refresh. Open our own mapped image directly, even
        // if its old pathname has disappeared or has been reused.
        Self::spawn(std::path::Path::new("/proc/self/exe"), mode)
    }
    pub fn start_owner_pending(stage: &launcher::Stage) -> Result<Self> {
        Self::pending(&stage.worker(), "--c5-launch-owner")
    }
    #[cfg(feature = "boot-lab")]
    pub fn launch_lab(stage: &launcher::Stage) -> Result<Self> {
        Self::spawn(&stage.worker(), "--c5-launch-lab-owner")
    }
    #[cfg(feature = "boot-lab")]
    pub fn observe_owner_pending(stage: &launcher::Stage) -> Result<Self> {
        Self::pending(&stage.worker(), "--c5-launch-observe-owner")
    }
    fn spawn(image: &std::path::Path, mode: &str) -> Result<Self> {
        let mut g = Self::pending(image, mode)?;
        g.expect("ready", 9500)?;
        Ok(g)
    }
    fn pending(image: &std::path::Path, mode: &str) -> Result<Self> {
        let mut p = Command::new(image)
            .arg(mode)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .map_err(|_| "start guard")?;
        let rx = receive(p.stdout.take().ok_or("guard stdout")?)?;
        let tx = p.stdin.take();
        Ok(Self { p, tx, rx })
    }
    pub fn reply(&mut self, ms: u64) -> Result<String> {
        self.rx
            .recv_timeout(Duration::from_millis(ms))
            .map_err(|e| match e {
                std::sync::mpsc::RecvTimeoutError::Timeout => "guard timeout",
                std::sync::mpsc::RecvTimeoutError::Disconnected => {
                    "guard exited without acknowledgement"
                }
            })
    }
    pub fn expect(&mut self, label: &str, ms: u64) -> Result<()> {
        check(self.reply(ms)? == label, "guard reply")
    }
    pub fn send(&mut self, line: &str) -> Result<()> {
        let out = self.tx.as_mut().ok_or("no watchdog")?;
        writeln!(out, "{line}").map_err(|_| "guard pipe")
    }
    pub fn finish(mut self, line: &str) -> Result<()> {
        let _ = self.send("release");
        self.join(line)
    }
    pub fn disconnect(self) -> Result<()> {
        self.join("recovered")
    }
    pub fn join(mut self, line: &str) -> Result<()> {
        self.tx.take();
        self.expect(line, 67000)?;
        self.join_exit()
    }
    pub fn join_exit(mut self) -> Result<()> {
        self.tx.take();
        check(
            self.p.wait().map_err(|_| "guard wait")?.success(),
            "watchdog refused release",
        )
    }
}
pub(super) fn say(s: &str) -> Result<()> {
    writeln!(std::io::stdout().lock(), "{s}").map_err(|_| "watchdog stdout")
}
pub(super) fn await_release(
    rx: &Receiver<String>,
    start: u64,
    hard: u64,
    period: u64,
) -> &'static str {
    await_clock(rx, start, hard, period, now)
}
pub(super) fn await_clock(
    rx: &Receiver<String>,
    start: u64,
    hard: u64,
    period: u64,
    clock: impl Fn() -> u64,
) -> &'static str {
    let mut deadline = start + period;
    loop {
        let t = clock();
        if t >= hard {
            return "hard";
        }
        if t >= deadline {
            return "expired";
        }
        match rx.recv_timeout(Duration::from_micros(hard.min(deadline) - t)) {
            Ok(x) if x == "release" => return "release",
            Ok(x) if x == "tick" => {
                let at = clock();
                if at >= deadline || at >= hard {
                    return "invalid";
                }
                deadline = at + period
            }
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

pub(super) fn armed(rx: &Receiver<String>) -> Result<()> {
    say("ready")?;
    check(
        rx.recv_timeout(Duration::from_secs(4)).as_deref() == Ok("armed"),
        "missing guard request",
    )?;
    say("armed")
}
// A direct ARC settings test owns just one known value for a bounded interval.
// The guard restores it even if the main process disappears.
#[derive(Clone, Copy, PartialEq)]
pub(super) enum Excursion {
    Auto,
    Speaker,
}
impl Excursion {
    pub fn mode(self) -> &'static str {
        if self == Self::Auto {
            "--c5-auto-guard"
        } else {
            "--c5-speaker-guard"
        }
    }
    pub fn key(self) -> &'static str {
        if self == Self::Auto {
            "soundOutputDigital"
        } else {
            "soundOutput"
        }
    }
    pub fn index(self) -> usize {
        usize::from(self == Self::Auto)
    }
    pub fn target(self) -> &'static str {
        if self == Self::Auto {
            "auto"
        } else {
            "tv_speaker"
        }
    }
    pub fn away(self) -> [&'static str; 5] {
        let mut m = ORDINARY;
        m[self.index()] = self.target();
        m
    }
    pub fn set(self, outbound: bool) -> Result<()> {
        let (old, new) = if outbound {
            (ORDINARY, self.away())
        } else {
            (self.away(), ORDINARY)
        };
        check(menu()? == old, "unowned menu")?;
        if outbound {
            check(
                foreground()? == "3" && owner()? > 0 && !receiver()?.0,
                "ARC guard scope",
            )?;
        }
        luna(
            "setting",
            json!({"category":"sound","settings":{(self.key()):new[self.index()]}}),
        )?;
        Ok(())
    }
}
pub(super) fn sound_history() -> Result<String> {
    let state = luna(
        "menu",
        json!({"category":"sound","keys":["prevSoundOutput"]}),
    )?;
    state["settings"]["prevSoundOutput"]
        .as_str()
        .filter(|s| matches!(*s, "tv_speaker" | "external_arc" | "tv_external_speaker"))
        .map(str::to_owned)
        .ok_or("unknown output history")
}
pub(super) fn direct_guard(leg: Excursion) -> Result<()> {
    system()?;
    let previous = sound_history()?;
    check(
        owner()? > 0
            && foreground()? == "3"
            && menu()? == ORDINARY
            && !receiver()?.0
            && model()? == profile::TRIAL
            && database()? == [DB, profile::CHANGED]
            && pins()? == [1, 1],
        "ARC menu preimage",
    )?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let t = now();
    let _ = await_release(&rx, t, t + 7_000_000, 6_500_000);
    for _ in 0..4 {
        if let Ok(m) = menu() {
            if m == ORDINARY {
                break;
            }
            check(m == leg.away(), "unrelated sound selection")?;
            let _ = leg.set(false);
        }
        sleep(550);
    }
    sleep(500);
    check(menu()? == ORDINARY, "ARC menu rollback")?;
    let current = sound_history()?;
    if current != previous && leg == Excursion::Speaker {
        check(
            matches!(current.as_str(), "tv_speaker" | "external_arc"),
            "unexpected speaker history",
        )?;
        luna(
            "setting",
            json!({"category":"sound","settings":{"prevSoundOutput":previous}}),
        )?;
        sleep(450);
    }
    check(
        menu()? == ORDINARY && sound_history()? == previous,
        "ARC history readback",
    )?;
    say("restored")
}
pub(super) fn input_guard() -> Result<()> {
    system()?;
    check(
        absent()? && foreground()? == "1" && model()? == "TrueHD" && database()? == [DB, FACTORY],
        "stock input owner",
    )?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let t = now();
    let _ = await_release(&rx, t, t + 22_000_000, 19_000_000);
    check(
        absent()? && model()? == "TrueHD" && menu()? == ORDINARY,
        "input guard precondition",
    )?;
    profile::home()?;
    say("restored")
}
pub(super) fn setting_guard() -> Result<()> {
    system()?;
    check(
        menu()? == ORDINARY && receiver()?.0,
        "settings guard preimage",
    )?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let t = now();
    let _ = await_release(&rx, t, t + 12_000_000, 10_000_000);
    for _ in 0..4 {
        if profile::toggle(true).is_ok() {
            return say("restored");
        }
        sleep(650)
    }
    Err("setting rollback")
}
pub(super) fn model_guard(native: bool) -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let t = now();
    let reason = await_release(&rx, t, t + 205_000_000, 38_000_000);
    if reason != "release" {
        sleep(3900)
    }
    if native {
        profile::native_restore(&base)?;
    } else {
        profile::finish(&base)?;
    }
    say("restored")
}
pub(super) fn driver_guard() -> Result<()> {
    system()?;
    let enhanced = receiver()?.0;
    check(
        model()? == profile::TRIAL && database()? == [DB, profile::CHANGED] && absent()?,
        "driver preimage",
    )?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let original = driver::audit(enhanced)?;
    check(
        rx.try_recv()
            .is_err_and(|e| matches!(e, std::sync::mpsc::TryRecvError::Empty)),
        "cancelled audit",
    )?;
    driver::active(enhanced, &original, || {
        let t = now();
        say("active")?;
        let duration = if enhanced { 135_000_000 } else { 36_000_000 };
        let reason = await_release(
            &rx,
            t,
            t + duration,
            if enhanced { 12_000_000 } else { 15_000_000 },
        );
        if reason != "release" {
            sleep(900)
        }
        Ok(())
    })?;
    say("removed")
}
pub(super) fn armed_guard(mode: &str) -> Result<Guard> {
    let mut g = Guard::start(mode)?;
    g.send("armed")?;
    g.expect("armed", 1800)?;
    Ok(g)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn direct_menu_scope() {
        for trip in [Excursion::Auto, Excursion::Speaker] {
            let mut menu = trip.away();
            assert_ne!(menu, ORDINARY);
            assert_eq!(menu[trip.index()], trip.target());
            menu[trip.index()] = ORDINARY[trip.index()];
            assert_eq!(menu, ORDINARY);
        }
    }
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
