//! The optional run-parts executable stays in the foreground until the
//! installed worker confirms the first driver load. Homebrew owns its flag.
use super::*;
use rustix::event::{poll, PollFd, PollFlags, Timespec};
use std::fs;
use std::io::Read;
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::net::UnixStream;
use std::time::Instant;

const SSH: &str = "/var/luna/preferences/webosbrew_sshd_enabled";
const FLAG: &str = "/var/luna/preferences/webosbrew_failsafe";
const SERVER: &str =
    "/media/developer/apps/usr/palm/services/org.webosbrew.hbchannel.service/bin/dropbear";
const DELAY: Duration = Duration::from_secs(10);

fn root_file(path: &str) -> bool {
    fs::symlink_metadata(path).is_ok_and(|m| m.is_file() && m.uid() == 0 && m.mode() & 0o022 == 0)
}
fn listener(line: &str) -> Option<u64> {
    let mut f = line.split_ascii_whitespace();
    if f.nth(1)? != "00000000:0016" || f.nth(1)? != "0A" || f.nth(3)? != "0" {
        return None;
    }
    f.nth(1)?.parse().ok().filter(|i| *i != 0)
}
fn ssh_process() -> Option<u32> {
    let pid = number("/var/run/dropbear.pid").ok()?;
    let proc = Path::new("/proc").join(pid.to_string());
    if pid <= 1 || fs::read_link(proc.join("exe")).ok()? != Path::new(SERVER) {
        return None;
    }
    let inode = text("/proc/net/tcp").ok()?.lines().find_map(listener)?;
    let want = format!("socket:[{inode}]");
    let owned = fs::read_dir(proc.join("fd"))
        .ok()?
        .flatten()
        .any(|fd| fs::read_link(fd.path()).is_ok_and(|s| s == Path::new(&want)));
    owned.then_some(pid as u32)
}
// A connected IPv4 LAN route with carrier suffices, including isolated
// networks without a default gateway. No outbound test, login or DNS.
fn network() -> bool {
    text("/proc/net/route").is_ok_and(|routes| {
        routes.lines().any(|line| {
            let fields: Vec<_> = line.split_ascii_whitespace().collect();
            if fields.len() < 8
                || fields[0] == "lo"
                || fields[1] == "00000000"
                || fields[2] != "00000000"
                || fields[7] == "FFFFFFFF"
                || fields[3] != "0001"
            {
                return false;
            }
            text(&format!("/sys/class/net/{}/operstate", fields[0])).is_ok_and(|v| v.trim() == "up")
        })
    })
}
fn eligible(enabled: bool, running: Option<u32>, lan: bool) -> Result<u32> {
    check(enabled, "SSH startup disabled")?;
    let id = running.ok_or("SSH not listening")?;
    check(lan, "network unavailable")?;
    Ok(id)
}
fn ssh() -> Result<u32> {
    eligible(root_file(SSH), ssh_process(), network())
}
pub(super) fn prerequisites() -> Result<()> {
    // Only the reviewed startup sequence is eligible for the automatic
    // path. A Homebrew update must be requalified before auto-loading.
    check(
        sha(&raw("/var/lib/webosbrew/startup.sh", 65536)?)
            == "645a28b658f4c2567dfd052de7b3e99d0a76b662d372a58278c5476f8488bda7",
        "Homebrew startup changed",
    )?;
    ssh().map(|_| ())
}

fn homebrew() -> bool {
    root_file("/tmp/webosbrew_startup") && root_file(FLAG)
}
// The worker does not read commands. Give it a dedicated socket on fd 0.
// Neither diagnostic JSON on stdout nor errors on stderr can signal ready.
fn notify_ready(socket: impl AsFd) -> bool {
    rustix::io::write(socket, b"R") == Ok(1)
}
fn read_ready(mut pipe: UnixStream, timeout: Timespec) -> bool {
    let mut fds = [PollFd::new(&pipe, PollFlags::IN)];
    let notified = poll(&mut fds, Some(&timeout)).is_ok_and(|n| n > 0);
    let mut byte = [0];
    notified && pipe.read_exact(&mut byte).is_ok() && byte == *b"R"
}
pub(in crate::device) fn homebrew_start() -> Result<()> {
    let l = Layout::system();
    check(
        disk(std::env::current_exe())? == l.job && homebrew(),
        "Homebrew startup only",
    )?;
    {
        let _guard = trusted_disk(&l)?;
        let app = self_bytes()?;
        l.verify(&app)?;
        check(l.hook(&app)?, "startup cancelled")?;
    }
    let (pipe, ack) = UnixStream::pair().map_err(|_| "startup handshake")?;
    let mut child = Command::new(l.installed_exe())
        .args(["--c5-app", "boot-run"])
        .env_clear()
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .env("LANG", "C")
        .current_dir(&l.root)
        .stdin(Stdio::from(OwnedFd::from(ack)))
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "start supervisor")?;
    // No persistent flag of our own. Never hold up other Homebrew jobs
    // indefinitely. A lost foreground parent vetoes any pending insertion.
    let timeout = Timespec {
        tv_sec: 55,
        tv_nsec: 0,
    };
    if read_ready(pipe, timeout) {
        syslog::detail("boot_ready", format_args!("verified=1"));
    } else {
        syslog::detail("boot_skipped", format_args!("handshake=0"));
        let _ = child.try_wait();
    }
    Ok(())
}

pub(in crate::device::launcher) struct Window {
    parent: u32,
    daemon: u32,
    begun: Instant,
}
impl Window {
    fn attached(&self) -> bool {
        rustix::process::getppid().is_some_and(|p| p.as_raw_pid() as u32 == self.parent)
            && homebrew()
            && fs::read_link(format!("/proc/{}/exe", self.parent))
                .is_ok_and(|p| p == Layout::system().job)
            && fs::symlink_metadata(Layout::system().job)
                .is_ok_and(|m| m.is_file() && m.mode() & 0o7777 == 0o700)
    }
    pub(in crate::device::launcher) fn valid(&self) -> bool {
        self.attached() && ssh() == Ok(self.daemon)
    }
    pub(in crate::device::launcher) fn expired(&self) -> bool {
        self.begun.elapsed() >= Duration::from_secs(35)
    }
    pub(in crate::device::launcher) fn complete(self) -> bool {
        self.valid() && !self.expired() && notify_ready(std::io::stdin())
    }
}
fn countdown(
    mut elapsed: impl FnMut() -> Duration,
    mut ready: impl FnMut() -> bool,
    mut wait: impl FnMut(Duration),
) -> Result<()> {
    loop {
        check(ready(), "startup cancelled")?;
        let remaining = DELAY.saturating_sub(elapsed());
        if remaining.is_zero() {
            return Ok(());
        }
        wait(remaining.min(Duration::from_millis(500)));
    }
}
pub(super) fn start_worker() -> Result<()> {
    let l = Layout::system();
    production()?;
    let parent = rustix::process::getppid()
        .ok_or("no startup parent")?
        .as_raw_pid() as u32;
    let mut window = Window {
        parent,
        daemon: 0,
        begun: Instant::now(),
    };
    check(
        window.attached()
            && disk(std::env::current_exe())? == l.installed_exe()
            && disk(std::env::current_dir())? == l.root,
        "Homebrew startup only",
    )?;
    // Dropbear can start before DHCP. No clock starts until the listener
    // belongs to the enabled Homebrew daemon and the LAN is available.
    while !network() && window.begun.elapsed() < Duration::from_secs(8) {
        check(root_file(SSH) && window.attached(), "startup cancelled")?;
        sleep(250);
    }
    prerequisites()?;
    window.daemon = ssh()?;
    window.begun = Instant::now();
    syslog::detail("boot_wait", format_args!("delay_ms=10000 ssh=1 lan=1"));
    countdown(
        || window.begun.elapsed(),
        || window.valid(),
        std::thread::sleep,
    )?;
    {
        // No installation lock is held during the cancellable delay.
        let _guard = trusted_disk(&l)?;
        let app = self_bytes()?;
        l.verify(&app)?;
        check(
            l.hook(&app)? && window.valid() && !window.expired(),
            "startup cancelled",
        )?;
        syslog::detail(
            "boot_begin",
            format_args!("wait_ms={}", window.begun.elapsed().as_millis()),
        );
        // Only explicit foreground actions can force a return-port HPD.
        // The ordinary watchdog reconciles the current input profiles.
        authorize(&l)?;
    }
    worker(&l, Some(window))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::Cell;
    #[test]
    fn recovery_json_cannot_complete_the_homebrew_handshake() {
        let timeout = Timespec {
            tv_sec: 2,
            tv_nsec: 0,
        };
        for ready in [false, true] {
            let (pipe, ack) = UnixStream::pair().unwrap();
            let child = Command::new("/bin/sh")
                .args([
                    "-c",
                    if ready {
                        "echo '{\"stage\":\"after_load\"}'; echo status >&2; printf R >&0"
                    } else {
                        "echo R; echo R >&2"
                    },
                ])
                .stdin(Stdio::from(OwnedFd::from(ack)))
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status()
                .unwrap();
            assert!(child.success());
            assert_eq!(read_ready(pipe, timeout), ready);
        }
        let (pipe, ack) = UnixStream::pair().unwrap();
        assert!(notify_ready(ack));
        assert!(read_ready(pipe, timeout));
    }
    #[test]
    fn only_the_enabled_listening_server_with_network_qualifies() {
        for enabled in [true, false] {
            for daemon in [Some(6375), None] {
                for lan in [true, false] {
                    assert_eq!(
                        eligible(enabled, daemon, lan).is_ok(),
                        enabled && daemon.is_some() && lan
                    );
                }
            }
        }
        let line =
            "4: 00000000:0016 00000000:0000 0A 00000000:00000000 00:00000000 00000000 0 0 69280 1";
        assert_eq!(listener(line), Some(69280));
        for (a, b) in [
            ("0016", "0017"),
            ("0A", "01"),
            ("00000000:0016", "0100007F:0016"),
            (" 0 0 ", " 1 0 "),
        ] {
            assert_eq!(listener(&line.replace(a, b)), None);
        }
    }
    #[test]
    fn continuous_ten_seconds_including_the_final_sample() {
        for lost in [None, Some(0), Some(500), Some(9500), Some(10000)] {
            let time = Cell::new(Duration::ZERO);
            let result = countdown(
                || time.get(),
                || Some(time.get().as_millis()) != lost,
                |d| time.set(time.get() + d),
            );
            assert_eq!(result.is_ok(), lost.is_none());
            assert_eq!(time.get().as_millis(), lost.unwrap_or(10000));
        }
    }
}
