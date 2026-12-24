use super::*;
use std::cell::{Cell, RefCell};
use std::collections::VecDeque;
use std::fs;
use std::os::unix::fs::DirBuilderExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

pub(super) struct Scratch(pub(super) PathBuf);
impl Scratch {
    pub(super) fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let p = std::env::temp_dir().join(format!(
            "c5-launch-test-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::DirBuilder::new().mode(0o700).create(&p).unwrap();
        Self(p.canonicalize().unwrap())
    }
    pub(super) fn open(&self) -> Store {
        Store::open(
            &self.0,
            "fixture-a".into(),
            rustix::process::geteuid().as_raw(),
        )
        .unwrap()
    }
    pub(super) fn lock(&self) -> Locked {
        self.open().lock().unwrap()
    }
    pub(super) fn arm(&self, c: Config) {
        self.lock().prepare(c, || Ok(())).unwrap()
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap()
    }
}
pub(super) fn config() -> Config {
    Config {
        policy: Policy::PowerOn,
        cycle: Cycle::Recurring,
    }
}

struct Fake<'a> {
    dir: &'a Scratch,
    source: &'static str,
    fail: &'static str,
    calls: RefCell<Vec<&'static str>>,
    checks: Cell<usize>,
    busy: Cell<u32>,
    standby: bool,
    settling: Cell<u32>,
}
impl<'a> Fake<'a> {
    fn new(dir: &'a Scratch, source: &'static str) -> Self {
        Self {
            dir,
            source,
            fail: "",
            calls: RefCell::new(vec![]),
            checks: Cell::new(0),
            busy: Cell::new(0),
            standby: false,
            settling: Cell::new(0),
        }
    }
    fn step(&self, s: &'static str) -> Result<()> {
        self.calls.borrow_mut().push(s);
        check(self.fail != s, "injected")
    }
}
impl Backend for Fake<'_> {
    type Candidate = &'static str;
    fn identify(&self, p: Policy) -> Result<Self::Candidate> {
        self.step("identify")?;
        check(
            p == Policy::PowerOn || self.source.starts_with("DTS"),
            "first stream still pending",
        )?;
        Ok(self.source)
    }
    fn ticket(c: &Self::Candidate) -> Result<String> {
        Ok(sha(c.as_bytes()))
    }
    fn audit(&self, _: &Self::Candidate) -> Result<String> {
        assert_eq!(self.dir.open().status().unwrap().unwrap().0, "spent");
        self.step("audit")?;
        Ok("diagnostic".into())
    }
    fn verify(&self, _: &Self::Candidate) -> Result<()> {
        let n = self.checks.get();
        self.checks.set(n + 1);
        self.step(["initial", "audited", "confirmed"][n])
    }
    fn run(
        &self,
        _: &Self::Candidate,
        proof: &str,
        work: impl FnOnce(u64) -> Result<()>,
    ) -> Result<()> {
        assert_eq!(proof, "diagnostic");
        self.step("activate")?;
        let outcome = work(70);
        self.step("quiet")?;
        self.step("remove")?;
        outcome
    }
    fn healthy(&self, id: u64) -> Result<()> {
        assert_eq!(id, 70);
        self.step("healthy")
    }
    fn standby_ready(&self, id: u64) -> bool {
        assert_eq!(id, 70);
        if self.settling.get() != 0 {
            self.settling.set(self.settling.get() - 1);
            return false;
        }
        self.standby
    }
    fn standby_pending(&self) -> bool {
        self.standby
    }
    fn request_idle(&self, id: u64) -> bool {
        assert_eq!(id, 70);
        self.step("detach").is_ok()
    }
    fn can_release(&self, id: u64) -> bool {
        assert_eq!(id, 70);
        let remaining = self.busy.get();
        self.busy.set(remaining.saturating_sub(1));
        remaining == 0
    }
    fn released(&self) -> Result<()> {
        self.step("released")
    }
}

struct Events<'a> {
    dir: &'a Scratch,
    input: VecDeque<&'static str>,
    output: Vec<String>,
}
impl<'a> Events<'a> {
    fn new(dir: &'a Scratch, events: &[&'static str]) -> Self {
        Self {
            dir,
            input: events.to_vec().into(),
            output: vec![],
        }
    }
}
impl Wire for Events<'_> {
    fn read(&mut self, _: u64) -> Result<String> {
        match self.input.pop_front().ok_or("eof")? {
            "stop" => {
                self.dir.open().signal(Request::Stop).unwrap();
                Ok("tick".into())
            }
            "disable" => {
                self.dir.open().signal(Request::Disable).unwrap();
                Ok("tick".into())
            }
            "disabled-before-confirm" => {
                self.dir.open().signal(Request::Disable).unwrap();
                Ok("confirmed".into())
            }
            x if x.starts_with("probe ") => Ok(format!("check {}", sha(&x.as_bytes()[6..]))),
            x => Ok(x.into()),
        }
    }
    fn send(&mut self, msg: &str) -> Result<()> {
        self.output.push(msg.into());
        Ok(())
    }
}

#[test]
fn both_policies_either_cycle_and_already_playing_dts() {
    for policy in [Policy::PowerOn, Policy::FirstStream] {
        for cycle in [Cycle::Once, Cycle::Recurring] {
            for (source, probe) in [
                ("DTS", "probe DTS"),
                ("DTS_HD", "probe DTS_HD"),
                ("idle", "probe idle"),
                ("PCM", "probe PCM"),
            ] {
                let s = Scratch::new();
                let c = Config { policy, cycle };
                s.arm(c);
                let backend = Fake::new(&s, source);
                let wait = policy == Policy::FirstStream && matches!(source, "idle" | "PCM");
                let seq = if wait {
                    vec![probe, "stop"]
                } else {
                    vec!["tick", probe, "confirmed", "tick", "tick", "stop"]
                };
                let mut e = Events::new(&s, &seq);
                owner_loop(s.lock(), &backend, &mut e).unwrap();
                if wait {
                    assert_eq!(e.output, [policy.name(), "changed", "stopped"]);
                    assert!(!backend.calls.borrow().contains(&"audit"));
                } else {
                    assert_eq!(
                        e.output,
                        [
                            policy.name(),
                            "listening",
                            "audited",
                            "active 70",
                            "resident",
                            "resident",
                            "stopped"
                        ]
                    );
                    assert_eq!(
                        backend
                            .calls
                            .borrow()
                            .iter()
                            .filter(|s| **s == "activate")
                            .count(),
                        1
                    );
                }
                assert_eq!(
                    s.lock().ready().unwrap().is_some(),
                    wait || cycle == Cycle::Recurring
                );
            }
        }
    }
}
#[test]
fn syslog_outages_cannot_stop_streams_or_authorize_a_failed_shutdown() {
    use std::io;
    use std::net::{Ipv4Addr, SocketAddr, SocketAddrV4, UdpSocket};
    static SENDS: AtomicUsize = AtomicUsize::new(0);
    fn offline(_: SocketAddrV4, _: &[u8]) -> io::Result<usize> {
        let errors = [
            io::ErrorKind::WouldBlock,
            io::ErrorKind::NetworkUnreachable,
            io::ErrorKind::ConnectionRefused,
            io::ErrorKind::PermissionDenied,
        ];
        Err(errors[SENDS.fetch_add(1, Ordering::SeqCst) % errors.len()].into())
    }
    let socket = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
    let SocketAddr::V4(dest) = socket.local_addr().unwrap() else {
        panic!()
    };
    drop(socket);
    // Real UDP to an absent local collector, then errors on every event.
    for errors in [false, true] {
        syslog::simulate(dest, errors.then_some(offline), || {
            for policy in [Policy::PowerOn, Policy::FirstStream] {
                for (source, probe) in [("DTS", "probe DTS"), ("DTS_HD", "probe DTS_HD")] {
                    for (fault, ack, renew) in [
                        ("", "ack-standby", true),
                        ("", "bad", false),
                        ("remove", "ack-standby", false),
                        ("released", "ack-standby", false),
                        ("healthy", "ack-standby", false),
                    ] {
                        let s = Scratch::new();
                        let c = Config {
                            policy,
                            cycle: Cycle::Recurring,
                        };
                        s.arm(c);
                        let mut b = Fake::new(&s, source);
                        b.standby = true;
                        b.settling.set(2);
                        b.fail = fault;
                        let mut w =
                            Events::new(&s, &[probe, "confirmed", "tick", "tick", "tick", ack]);
                        assert_eq!(owner_loop(s.lock(), &b, &mut w).is_ok(), renew);
                        assert_eq!(s.lock().ready().unwrap(), renew.then_some(c));
                        assert_eq!(s.lock().unconfirmed(), !renew);
                        if renew {
                            assert_eq!(
                                &w.output[2..],
                                [
                                    "active 70",
                                    "settling",
                                    "settling",
                                    "standby-released",
                                    "parked"
                                ]
                            );
                            let next = Fake::new(&s, source);
                            let mut w =
                                Events::new(&s, &[probe, "confirmed", "tick", "tick", "disable"]);
                            owner_loop(s.lock(), &next, &mut w).unwrap();
                            assert_eq!(
                                &w.output[2..],
                                ["active 70", "resident", "resident", "stopped"]
                            );
                            assert_eq!(s.open().request().unwrap(), Request::Disable);
                        } else {
                            for _ in 0..3 {
                                let next = Fake::new(&s, source);
                                let mut w = Events::new(&s, &[probe]);
                                owner_loop(s.lock(), &next, &mut w).unwrap();
                                assert_eq!(w.output, ["skipped"]);
                                assert!(next.calls.borrow().is_empty());
                            }
                        }
                    }
                }
            }
        });
    }
    assert!(SENDS.load(Ordering::SeqCst) >= 40);
}

#[test]
fn automatic_standby_needs_verified_release_and_controller_ack() {
    for policy in [Policy::PowerOn, Policy::FirstStream] {
        for (fault, last, renew) in [
            ("", "ack-standby", true),
            ("remove", "ack-standby", false),
            ("released", "ack-standby", false),
            ("", "bad", false),
            ("", "disable", false),
        ] {
            let s = Scratch::new();
            let c = Config {
                policy,
                cycle: Cycle::Recurring,
            };
            s.arm(c);
            let mut b = Fake::new(&s, "DTS");
            b.standby = true;
            b.fail = fault;
            let mut w = Events::new(&s, &["probe DTS", "confirmed", "tick", last]);
            let r = owner_loop(s.lock(), &b, &mut w);
            assert_eq!(r.is_ok(), renew);
            assert_eq!(s.lock().ready().unwrap(), renew.then_some(c));
            if renew {
                assert_eq!(
                    w.output,
                    [
                        policy.name(),
                        "audited",
                        "active 70",
                        "standby-released",
                        "parked"
                    ]
                );
                let next = Fake::new(&s, "DTS_HD");
                let mut e = Events::new(&s, &["probe DTS_HD", "confirmed", "disable"]);
                owner_loop(s.lock(), &next, &mut e).unwrap();
                assert!(e.output.contains(&"active 70".to_owned()));
            }
            assert_eq!(s.open().status().unwrap(), Some(("spent", c)));
        }
    }
}
#[test]
fn recurring_uses_one_receipt_across_two_owners_then_respects_disable() {
    use std::os::unix::fs::MetadataExt;
    for policy in [Policy::PowerOn, Policy::FirstStream] {
        let s = Scratch::new();
        let c = Config {
            policy,
            cycle: Cycle::Recurring,
        };
        s.arm(c);
        let inode = s.0.join("armed").metadata().unwrap().ino();
        for (source, probe, end) in [
            ("DTS", "probe DTS", "stop"),
            ("DTS_HD", "probe DTS_HD", "disable"),
        ] {
            assert_eq!(s.lock().ready().unwrap(), Some(c));
            assert_eq!(s.0.join("armed").metadata().unwrap().ino(), inode);
            let b = Fake::new(&s, source);
            b.busy.set(1);
            let mut w = Events::new(&s, &[probe, "confirmed", end, "tick"]);
            owner_loop(s.lock(), &b, &mut w).unwrap();
            assert_eq!(
                w.output,
                [policy.name(), "audited", "active 70", "draining", "stopped"]
            );
            assert_eq!(b.calls.borrow().last(), Some(&"released"));
        }
        assert_eq!(s.0.join("spent").metadata().unwrap().ino(), inode);
        assert_eq!(s.open().request().unwrap(), Request::Disable);
        let b = Fake::new(&s, "DTS");
        let mut w = Events::new(&s, &["probe DTS"]);
        owner_loop(s.lock(), &b, &mut w).unwrap();
        assert_eq!(w.output, ["skipped"]);
        assert!(b.calls.borrow().is_empty());
    }
}
#[test]
fn aborts_from_any_driver_stage_never_rearm() {
    for phase in [
        "initial",
        "audit",
        "audited",
        "confirmed",
        "activate",
        "healthy",
        "quiet",
        "remove",
        "released",
    ] {
        let s = Scratch::new();
        s.arm(config());
        let mut b = Fake::new(&s, "DTS");
        b.fail = phase;
        let mut ev = Events::new(&s, &["probe DTS", "confirmed", "tick", "stop"]);
        assert!(owner_loop(s.lock(), &b, &mut ev).is_err(), "{phase}");
        if phase == "audited" || phase == "confirmed" {
            assert!(ev.output.contains(&"audited".to_string()));
            assert!(!b.calls.borrow().contains(&"activate"));
        }
        assert_eq!(s.lock().ready().unwrap().is_some(), phase == "initial");
        assert_eq!(
            s.open().status().unwrap().unwrap().0,
            if phase == "initial" { "armed" } else { "spent" }
        );
        if phase == "quiet" {
            assert!(!b.calls.borrow().contains(&"remove"))
        }
    }
}
#[test]
fn veto_or_controller_loss_cannot_rearm() {
    for events in [
        vec!["probe DTS"],
        vec!["probe DTS", "disabled-before-confirm"],
        vec!["probe DTS", "confirmed"],
        vec!["probe DTS", "confirmed", "boom"],
        vec!["probe DTS", "confirmed", "disable"],
    ] {
        let s = Scratch::new();
        s.arm(config());
        let backend = Fake::new(&s, "DTS");
        let r = owner_loop(s.lock(), &backend, &mut Events::new(&s, &events));
        assert_eq!(r.is_ok(), events.contains(&"disable"));
        assert_eq!(s.open().status().unwrap().unwrap().0, "spent");
        if events.contains(&"confirmed") {
            assert!(backend.calls.borrow().contains(&"remove"))
        } else {
            assert!(!backend.calls.borrow().contains(&"activate"))
        }
    }
}
#[test]
fn stale_or_malformed_requests_do_not_spend_permit() {
    for request in [
        "probe DTS_HD",
        "check deadbeef",
        "confirmed",
        "release",
        "check ",
    ] {
        let s = Scratch::new();
        s.arm(config());
        let backend = Fake::new(&s, "DTS");
        assert!(owner_loop(s.lock(), &backend, &mut Events::new(&s, &[request])).is_err());
        assert!(!backend.calls.borrow().contains(&"audit"));
        assert!(s.lock().ready().unwrap().is_some());
    }
    for (m, k) in [
        ("first", "recurring"),
        ("disabled", "once"),
        ("power-on", "always"),
        ("", ""),
    ] {
        assert!(Config::parse(m, k).is_err());
    }
}
#[test]
fn explicit_disable_can_request_one_detach_but_must_keep_waiting_for_release() {
    let s = Scratch::new();
    s.arm(config());
    let backend = Fake::new(&s, "DTS_HD");
    backend.busy.set(3);
    let mut wire = Events::new(
        &s,
        &[
            "probe DTS_HD",
            "confirmed",
            "disable",
            "tick",
            "tick",
            "tick",
        ],
    );
    owner_loop(s.lock(), &backend, &mut wire).unwrap();
    assert_eq!(
        &wire.output[3..],
        ["draining", "draining", "draining", "stopped"]
    );
    let calls = backend.calls.borrow();
    assert_eq!(calls.iter().filter(|v| **v == "detach").count(), 1);
    assert!(calls.ends_with(&["healthy", "quiet", "remove", "released"]));
}
#[test]
fn ordinary_stop_never_requests_a_viewer_close() {
    let s = Scratch::new();
    s.arm(config());
    let backend = Fake::new(&s, "DTS_HD");
    backend.busy.set(1);
    let mut wire = Events::new(&s, &["probe DTS_HD", "confirmed", "stop", "tick"]);
    owner_loop(s.lock(), &backend, &mut wire).unwrap();
    assert!(!backend.calls.borrow().contains(&"detach"));
}
#[test]
fn disable_during_playback_defers_unload_and_cancels_renewal() {
    let s = Scratch::new();
    s.arm(config());
    let backend = Fake::new(&s, "DTS_HD");
    backend.busy.set(2);
    let mut wire = Events::new(
        &s,
        &["probe DTS_HD", "confirmed", "stop", "disable", "tick"],
    );
    owner_loop(s.lock(), &backend, &mut wire).unwrap();
    assert_eq!(
        wire.output,
        [
            "power-on",
            "audited",
            "active 70",
            "draining",
            "draining",
            "stopped"
        ]
    );
    assert_eq!(s.open().request().unwrap(), Request::Disable);
    assert_eq!(s.open().status().unwrap().unwrap().0, "spent");
    assert_eq!(
        backend
            .calls
            .borrow()
            .iter()
            .filter(|s| **s == "remove")
            .count(),
        1
    );
    assert!(s.lock().reconcile(|| Ok(())).unwrap());
}
#[test]
fn duplicate_invocation_is_passive() {
    let s = Scratch::new();
    s.arm(config());
    let guard = s.lock();
    assert!(s.open().lock().is_err());
    drop(guard);
    drop(s.lock().claim(config(), |_| Ok(())).unwrap());
    let mut input = Events::new(&s, &[]);
    let b = Fake::new(&s, "idle");
    owner_loop(s.lock(), &b, &mut input).unwrap();
    assert_eq!(input.output, ["skipped"]);
    assert!(b.calls.borrow().is_empty());
}

#[cfg(target_arch = "x86_64")]
mod subprocess {
    use super::*;
    use std::io::{BufRead, BufReader, Write};
    use std::process::{Command, Stdio};
    // Run the very same ownership loop behind OS pipes, without linking a
    // test backend into a production entry point. Only the parent owns cleanup.
    #[test]
    fn child() {
        let Some(dir) = std::env::var_os("C5_TEST_LOCK_DIR") else {
            return;
        };
        let d = std::mem::ManuallyDrop::new(Scratch(dir.into()));
        let b = Fake::new(&d, "DTS_HD");
        let mut wire = Pipe(receive(std::io::stdin()).unwrap());
        let result = owner_loop(d.lock(), &b, &mut wire);
        if result.is_err() {
            assert!(b.calls.borrow().contains(&"remove"))
        }
    }
    #[test]
    fn killed_owner_and_dead_controller_stay_spent_but_verified_exit_rearms() {
        for action in ["kill", "eof", "stop"] {
            let s = Scratch::new();
            s.arm(config());
            let mut p = Command::new(std::env::current_exe().unwrap())
                .args([
                    "--exact",
                    "device::launcher::tests::subprocess::child",
                    "--nocapture",
                ])
                .env("C5_TEST_LOCK_DIR", &s.0)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .spawn()
                .unwrap();
            let mut tx = p.stdin.take().unwrap();
            let mut lines = BufReader::new(p.stdout.take().unwrap()).lines();
            let mut expect = |what: &str| assert!(lines.by_ref().any(|l| l.unwrap() == what));
            expect("power-on");
            writeln!(tx, "check {}", sha(b"DTS_HD")).unwrap();
            expect("audited");
            writeln!(tx, "confirmed").unwrap();
            expect("active 70");
            assert!(s.open().lock().is_err());
            if action == "kill" {
                p.kill().unwrap()
            }
            if action == "stop" {
                s.open().signal(Request::Stop).unwrap();
                writeln!(tx, "tick").unwrap();
                expect("stopped")
            }
            drop(tx);
            assert_eq!(p.wait().unwrap().success(), action != "kill");
            assert_eq!(s.lock().ready().unwrap().is_some(), action == "stop");
        }
    }
}
