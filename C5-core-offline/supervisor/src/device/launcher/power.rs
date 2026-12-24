//! Optional low-latency wakeup for the controller. A notification has no
//! authority over driver release. Only the owner samples power/audio.
use super::*;
use rustix::event::{poll, PollFd, PollFlags};
use rustix::pty::{self, OpenptFlags};
use std::fs::File;
use std::io::{self, Read};
use std::process::{Child, Command, Stdio};
use std::time::Instant;

const NORMAL: u64 = 1_000;
const FAST: u64 = 250;
const BURST_US: u64 = 10_000_000;

// Keep only one bounded record. A malformed/partial/oversized line
// cannot become a notification by being split across reads.
#[derive(Default)]
struct Lines {
    bytes: Vec<u8>,
    overflow: bool,
}
impl Lines {
    fn feed(&mut self, data: &[u8]) -> bool {
        let mut hint = false;
        for &c in data {
            if c == b'\n' {
                if !self.overflow {
                    if let Ok(v) = serde_json::from_slice::<Value>(&self.bytes) {
                        hint |= v["returnValue"] == true
                            && v["subscribed"] != false
                            && (v["state"] == "Active Standby"
                                || (v["state"] == "Active" && v["processing"].is_string()));
                    }
                }
                self.bytes.clear();
                self.overflow = false;
            } else if self.bytes.len() < 2048 {
                self.bytes.push(c);
            } else {
                self.overflow = true;
            }
        }
        hint
    }
}

struct Events {
    child: Child,
    tty: File,
    lines: Lines,
}
impl Events {
    fn start() -> io::Result<Self> {
        let mut cmd = Command::new("/usr/bin/luna-send");
        cmd.args([
            "-i",
            "luna://com.webos.service.tvpower/power/getPowerState",
            r#"{"subscribe":true}"#,
        ]);
        Self::spawn(cmd)
    }
    fn spawn(mut cmd: Command) -> io::Result<Self> {
        // LG's client expects a tty. Run it directly, without a shell,
        // a user-supplied URI, a reader thread or a detached grandchild.
        let flags = OpenptFlags::RDWR | OpenptFlags::NOCTTY | OpenptFlags::CLOEXEC;
        let master = pty::openpt(flags)?;
        pty::grantpt(&master)?;
        pty::unlockpt(&master)?;
        let peer = pty::ioctl_tiocgptpeer(&master, flags)?;
        let mode = rustix::fs::fcntl_getfl(&master)?;
        rustix::fs::fcntl_setfl(&master, mode | rustix::fs::OFlags::NONBLOCK)?;
        let child = cmd
            .env_clear()
            .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
            .env("LANG", "C")
            .stdin(peer.try_clone()?)
            .stdout(peer)
            .stderr(Stdio::null())
            .spawn()?;
        Ok(Self {
            child,
            tty: master.into(),
            lines: Lines::default(),
        })
    }
    fn wait(&mut self, duration: Duration) -> io::Result<bool> {
        let mut p = [PollFd::new(&self.tty, PollFlags::IN)];
        let limit = rustix::event::Timespec {
            tv_sec: duration.as_secs() as _,
            tv_nsec: duration.subsec_nanos().into(),
        };
        if poll(&mut p, Some(&limit))? == 0 {
            return Ok(false);
        }
        let mut buf = [0u8; 4096];
        let n = self.tty.read(&mut buf)?;
        if n == 0 {
            return Err(io::ErrorKind::UnexpectedEof.into());
        }
        Ok(self.lines.feed(&buf[..n]))
    }
}
impl Drop for Events {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[derive(Default)]
pub(super) struct Cadence {
    events: Option<Events>,
    since: Option<u64>,
}
impl Cadence {
    pub(super) fn for_cycle(c: Cycle) -> Self {
        let events = if c == Cycle::Recurring && cfg!(feature = "event-startup") {
            Events::start()
                .inspect_err(|_| trace::record(Milestone::PowerFallback))
                .ok()
        } else {
            None
        };
        Self {
            events,
            since: None,
        }
    }
    fn interval(&mut self, t: u64, settling: bool) -> u64 {
        if !settling {
            self.since = None;
            return NORMAL;
        }
        if t.saturating_sub(*self.since.get_or_insert(t)) < BURST_US {
            FAST
        } else {
            NORMAL
        }
    }
    pub(super) fn wait(&mut self, settling: bool) {
        let delay = Duration::from_millis(self.interval(now(), settling));
        let start = Instant::now();
        // One bounded read per heartbeat. A broken subscription never
        // spins, disarms the controller or prevents normal polling.
        if let Some(events) = self.events.as_mut() {
            match events.wait(delay) {
                Ok(true) if !settling => {
                    trace::record(Milestone::PowerHint);
                    std::thread::sleep(Duration::from_millis(FAST).saturating_sub(start.elapsed()));
                    return;
                }
                Err(_) => {
                    self.events = None;
                    trace::record(Milestone::PowerFallback);
                }
                _ => (),
            }
        }
        std::thread::sleep(delay.saturating_sub(start.elapsed()));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hints_are_bounded_and_cannot_replace_owner_samples() {
        let mut l = Lines::default();
        for msg in [
            "{}",
            r#"{"state":"Active Standby","returnValue":false}"#,
            r#"{"state":"Active","returnValue":true}"#,
            r#"{"state":"Active Standby","subscribed":false,"returnValue":true}"#,
        ] {
            assert!(!l.feed(format!("{msg}\n").as_bytes()));
        }
        assert!(!l.feed(br#"{"returnValue":true,"state":"Active "#));
        assert!(l.feed(b"Standby\"}\r\n"));
        assert!(!l.feed(&[b' '; 4096]));
        assert!(!l.feed(b"{\"returnValue\":true,\"state\":\"Active Standby\"}\n"));
        assert!(
            l.feed(b"{\"returnValue\":true,\"state\":\"Active\",\"processing\":\"Screen Off\"}\n")
        );
        let mut c = Cadence::default();
        assert_eq!(c.interval(0, false), NORMAL);
        for i in 0..40 {
            assert_eq!(c.interval(FAST * 1000 * i, true), FAST);
        }
        assert_eq!(c.interval(BURST_US, true), NORMAL);
        assert_eq!(c.interval(BURST_US + 1, false), NORMAL);
        assert_eq!(c.interval(BURST_US + 2, true), FAST);
    }
    #[cfg(not(target_arch = "arm"))]
    #[test]
    fn simulated_luna_pty_and_missing_client() {
        assert!(Events::spawn(Command::new("/no-such-c5-client")).is_err());
        let mut cmd = Command::new("/bin/echo");
        cmd.arg(r#"{"returnValue":true,"state":"Active Standby","subscribed":true}"#);
        let mut e = Events::spawn(cmd).unwrap();
        assert!(e.wait(Duration::from_secs(2)).unwrap());
        assert!(e.wait(Duration::from_secs(2)).is_err());
    }
}
