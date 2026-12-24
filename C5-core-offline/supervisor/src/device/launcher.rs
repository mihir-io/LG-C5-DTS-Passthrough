//! The same Rust executable has two processes. The listener observes the
//! source. The independent owner holds the directory lock, spends the
//! permission, verifies the live candidate and controls driver retirement.
//! No service installer, shell command, module path or EDID is read from disk.
use super::*;
use driver::late::local::startup;
use guard::{receive, say, Guard};
pub(super) use state::Locked;
use state::{Request, Store};
use std::os::unix::fs::MetadataExt;
use std::sync::mpsc::Receiver;

pub(super) mod app;
#[cfg(feature = "boot-lab")]
pub(in crate::device) mod boot_lab;
mod package;
mod power;
pub(super) mod syslog;
pub(super) mod trace;
use trace::Event as Milestone;
mod state;
#[cfg(feature = "boot-lab")]
mod trial;
pub(super) use package::Stage;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Policy {
    PowerOn,
    FirstStream,
}
impl Policy {
    fn name(self) -> &'static str {
        match self {
            Self::PowerOn => "power-on",
            Self::FirstStream => "first-stream",
        }
    }
    fn parse(s: &str) -> Result<Self> {
        match s {
            "power-on" => Ok(Self::PowerOn),
            "first-stream" => Ok(Self::FirstStream),
            _ => Err("invalid startup mode"),
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Cycle {
    Once,
    Recurring,
}
impl Cycle {
    fn name(self) -> &'static str {
        match self {
            Self::Once => "once",
            Self::Recurring => "recurring",
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Config {
    policy: Policy,
    cycle: Cycle,
}
impl Config {
    fn parse(mode: &str, cycle: &str) -> Result<Self> {
        let policy = Policy::parse(mode)?;
        let cycle = match cycle {
            "once" => Cycle::Once,
            "recurring" => Cycle::Recurring,
            _ => return Err("choose once or recurring"),
        };
        Ok(Self { policy, cycle })
    }
}

fn disk<T>(r: std::io::Result<T>) -> Result<T> {
    r.map_err(|_| "launcher lock or state check failed")
}

// Avoid extending an advisory lock through a concurrent fork before exec.
struct Exclusive(std::fs::File);
impl Drop for Exclusive {
    fn drop(&mut self) {
        let _ = self.0.unlock();
    }
}
// An installation supplies a private, durable working directory. The
// launcher stages the pinned pair in RAM only for an authorized start.
// No fallback to /tmp for permits and no automatic creation of a location.
fn store() -> Result<Store> {
    let path = disk(std::env::current_dir())?;
    check(
        path.file_name().is_some_and(|s| s == "c5-launcher")
            && rustix::process::geteuid().is_root(),
        "launcher directory",
    )?;
    store_for(&path, &raw("/proc/self/exe", 4_000_000)?)
}
fn store_for(path: &std::path::Path, bytes: &[u8]) -> Result<Store> {
    let build = format!("33.31.69:{}:{}", driver::IMAGE, sha(bytes));
    let d = disk(Store::open(path, build, 0))?;
    disk(d.durable())?;
    Ok(d)
}
fn stage() -> Result<()> {
    let exe = disk(std::env::current_exe())?;
    let dir = exe.parent().ok_or("no stage")?;
    let m = disk(dir.symlink_metadata())?;
    check(
        m.is_dir()
            && m.uid() == 0
            && m.mode() & 0o7777 == 0o700
            && dir.parent() == Some(std::path::Path::new("/tmp"))
            && dir
                .file_name()
                .is_some_and(|n| n.to_string_lossy().starts_with("c5-rust."))
            && exe.ends_with("c5-supervisor"),
        "private RAM stage",
    )?;
    // Called before spawning the owner's pipe reader.
    disk(std::env::set_current_dir(dir))?;
    driver::compatible()
}

fn model_ok(enabled: bool) -> Result<()> {
    let (name, digest) = if enabled {
        (profile::TRIAL, profile::CHANGED)
    } else {
        ("TrueHD", FACTORY)
    };
    check(
        model()? == name && database()? == [DB, digest] && owner()? == 0 && absent()?,
        "model or driver changed",
    )
}
fn restore_model() -> std::io::Result<()> {
    if !cfg!(feature = "boot-lab")
        && std::path::Path::new("/var/lib/webosbrew/c5-launcher/installation.json").try_exists()?
    {
        return app::restore_installed();
    }
    // No configuration rollback until the original software, absent
    // module and owned model are proven. Never restore a database image.
    system()
        .and_then(|_| check(owner()? == 0 && absent()?, "driver not retired"))
        .and_then(|_| profile::to_model(false))
        .and_then(|_| model_ok(false))
        .map(|_| trace::record(Milestone::ModelRestored))
        .map_err(std::io::Error::other)
}
fn restore(locked: &Locked) -> Result<()> {
    disk(locked.retire(restore_model))
}
fn disable() -> Result<()> {
    let d = store()?;
    disk(d.signal(Request::Disable))?;
    // If the owner is resident it will see the veto on its next tick.
    // Otherwise reconcile the saved LG field now. Keep the veto in either case.
    match d.lock() {
        Ok(l) => disk(l.reconcile(restore_model)).map(drop),
        Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => Ok(()),
        Err(_) => Err("cannot verify disabled state"),
    }
}
fn prepare(c: Config, after_model: impl FnOnce() -> Result<()>) -> Result<()> {
    let state = store()?;
    let locked = disk(state.lock())?;
    driver::references()?;
    package::verify()?;
    model_ok(false)?;
    disk(locked.prepare(c, || {
        profile::to_model(true)
            .and_then(|_| model_ok(true))
            .and_then(|_| after_model())
            .map_err(std::io::Error::other)
    }))
}

// Keep idle polling independent of the persistence operations. The only
// messages which can lead to a claim are fixed-size, fresh ticket digests.
pub(super) trait Backend {
    // Offline backends and the bounded lab do not operate HDMI.
    fn watch_profiles(&self) -> bool {
        false
    }
    type Candidate;
    fn identify(&self, policy: Policy) -> Result<Self::Candidate>;
    fn ticket(c: &Self::Candidate) -> Result<String>;
    fn audit(&self, c: &Self::Candidate) -> Result<String>;
    fn verify(&self, c: &Self::Candidate) -> Result<()>;
    fn run(
        &self,
        c: &Self::Candidate,
        original: &str,
        work: impl FnOnce(u64) -> Result<()>,
    ) -> Result<()>;
    fn healthy(&self, id: u64) -> Result<()>;
    fn standby_ready(&self, id: u64) -> bool;
    fn standby_pending(&self) -> bool {
        false
    }
    fn can_release(&self, id: u64) -> bool;
    // A close request is never proof of release. The next tick must
    // independently read the driver and observe a quiet audio path.
    fn request_idle(&self, id: u64) -> bool;
    fn released(&self) -> Result<()>;
}

trait Wire {
    fn read(&mut self, seconds: u64) -> Result<String>;
    fn send(&mut self, value: &str) -> Result<()>;
}
struct Pipe(Receiver<String>);
impl Wire for Pipe {
    fn read(&mut self, seconds: u64) -> Result<String> {
        self.0
            .recv_timeout(Duration::from_secs(seconds))
            .map_err(|_| "launcher lost or timed out")
    }
    fn send(&mut self, value: &str) -> Result<()> {
        say(value)
    }
}

fn owner_loop<B: Backend>(locked: Locked, b: &B, pipe: &mut impl Wire) -> Result<()> {
    let Some(c) = disk(locked.ready())? else {
        return pipe.send("skipped");
    };
    syslog::detail(
        "owner_start",
        format_args!("policy={} cycle={}", c.policy.name(), c.cycle.name()),
    );
    pipe.send(c.policy.name())?;
    let mut profiles =
        (c.cycle == Cycle::Recurring && b.watch_profiles()).then(standalone::ProfileWatch::default);
    loop {
        let message = pipe.read(25)?;
        if disk(locked.request())? != Request::Run {
            disk(locked.stopped_unloaded())?;
            return pipe.send("stopped");
        }
        if message == "tick" {
            if let Some(watch) = &mut profiles {
                watch.tick(0, || locked.ready().is_ok_and(|value| value == Some(c)));
            }
            pipe.send("listening")?;
            continue;
        }
        let digest = message
            .strip_prefix("check ")
            .filter(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit()))
            .ok_or("bad startup ticket")?;
        let candidate = match b.identify(c.policy) {
            Ok(s) if B::ticket(&s)? == digest => s,
            _ => {
                #[cfg(feature = "boot-lab")]
                eprintln!("owner changed {}", now());
                syslog::detail(
                    "owner_retry",
                    format_args!("reason=candidate_changed policy={}", c.policy.name()),
                );
                pipe.send("changed")?;
                continue;
            }
        };
        b.verify(&candidate)?;
        let lease = disk(locked.claim(c, |_| Ok(())))?;
        trace::record(Milestone::Claimed);
        #[cfg(feature = "boot-lab")]
        eprintln!("claim {}", now());
        let authorized = || check(disk(lease.request())? == Request::Run, "startup cancelled");
        authorized()?;
        let evidence = b
            .audit(&candidate)
            .inspect_err(|e| syslog::reason("audit_failed", e))?;
        trace::record(Milestone::AuditComplete);
        authorized()?;
        // The diagnostic is over. Both processes can now independently
        // re-read the live path. Neither can load on this message. The owner
        // still verifies once more after receiving confirmation.
        pipe.send("audited")?;
        b.verify(&candidate)?;
        check(pipe.read(9)? == "confirmed", "no activation confirmation")?;
        b.verify(&candidate)?;
        authorized()?;
        let mut parked = false;
        let mut viewer_closed = false;
        b.run(&candidate, &evidence, |id| {
            check(id != 0, "missing owner")?;
            b.healthy(id)?;
            authorized()?;
            pipe.send(&format!("active {id}"))?;
            loop {
                check(pipe.read(25)? == "tick", "unexpected resident request")?;
                b.healthy(id)
                    .inspect_err(|_| trace::record(Milestone::HealthFailed))?;
                let request = disk(lease.request())?;
                syslog::detail(
                    "owner",
                    format_args!(
                        "policy={} request={request:?} closed={}",
                        c.policy.name(),
                        u8::from(viewer_closed)
                    ),
                );
                if c.cycle == Cycle::Recurring && b.standby_ready(id) {
                    parked = request == Request::Run;
                    break;
                }
                if request != Request::Run {
                    // Stay supervised through a movie. A quiet candidate
                    // still has to pass the driver's full retirement check.
                    if b.can_release(id) {
                        break;
                    }
                    if request == Request::Disable && !viewer_closed {
                        viewer_closed = b.request_idle(id);
                    }
                    pipe.send("draining")?;
                    continue;
                }
                if c.cycle == Cycle::Recurring && b.standby_pending() {
                    // Never refresh an EDID during a power transition.
                    pipe.send("settling")?;
                    continue;
                }
                if let Some(watch) = &mut profiles {
                    watch.tick(id, || {
                        matches!(lease.request(), Ok(Request::Run)) && b.healthy(id).is_ok()
                    });
                }
                pipe.send("resident")?;
            }
            Ok(())
        })?;
        b.released()
            .inspect_err(|_| trace::record(Milestone::ReleaseFailed))?;
        trace::record(Milestone::Retired);
        if parked && disk(lease.request())? == Request::Run {
            trace::record(Milestone::StandbyReleased);
            pipe.send("standby-released")
                .and_then(|()| check(pipe.read(6)? == "ack-standby", "standby acknowledgement"))
                .inspect_err(|_| trace::record(Milestone::AckFailed))?;
            trace::record(Milestone::StandbyAck);
            if disk(lease.request())? == Request::Run {
                disk(lease.standby_exit())
                    .inspect_err(|_| trace::record(Milestone::RearmFailed))?;
                trace::record(Milestone::Standby);
                #[cfg(feature = "boot-lab")]
                eprintln!("standby renewed {}", now());
                return pipe.send("parked");
            }
        }
        disk(lease.clean_exit())?;
        return pipe.send("stopped");
    }
}

fn owner_main() -> Result<()> {
    let locked = disk(store()?.lock())?;
    let ready = disk(locked.ready())?;
    let tv = if ready.is_some() {
        startup::Tv::open()
    } else {
        startup::Tv::empty()
    };
    let d = store()?;
    if let Some(c) = ready {
        stage()?;
        tv.preview(c.policy);
    }
    let mut pipe = Pipe(receive(std::io::stdin())?);
    say("ready")?;
    check(pipe.read(5)? == "begin", "launcher handshake")?;
    let outcome =
        owner_loop(locked, &tv, &mut pipe).inspect_err(|_| trace::record(Milestone::OwnerFailed));
    // Reopen exclusively. A competing launcher, changed mount, corrupt
    // receipt or a still-busy driver vetoes recovery. No automatic rearm.
    let final_lock = disk(d.lock())?;
    disk(final_lock.reconcile(restore_model))?;
    outcome
}

// Let the controller take its own read-only sample during the checked
// copy to RAM. Keep the lock until the copy passes, then start the
// independent owner without waiting for the controller's HDMI queries.
fn startup_pair(
    locked: Locked,
    spawn: fn(&Stage) -> Result<Guard>,
) -> Result<(Stage, Guard, startup::Tv)> {
    std::thread::scope(|scope| {
        let first = disk(
            std::thread::Builder::new()
                .stack_size(512 * 1024)
                .spawn_scoped(scope, startup::Tv::open),
        )?;
        let stage = Stage::prepare()?;
        drop(locked);
        let g = spawn(&stage)?;
        let tv = first.join().map_err(|_| "startup sample failed")?;
        Ok((stage, g, tv))
    })
}

fn supervise() -> Result<()> {
    let mut wake = None;
    loop {
        let locked = disk(store()?.lock())?;
        let Some(config) = disk(locked.ready())? else {
            if locked.unconfirmed() {
                trace::record(Milestone::BootUnconfirmed);
            }
            disk(locked.reconcile(restore_model))?;
            if disk(locked.request())? == Request::Stop {
                disk(locked.stopped_unloaded())?;
            }
            return Ok(());
        };
        if let Some((previous, _)) = wake {
            check(config == previous, "changed standby configuration")?;
            // Hold the installation lock while asleep. A disable or stop
            // still works. Never start another owner on a transition.
            while disk(locked.request())? == Request::Run && !startup::awake_for_launch() {
                sleep(900);
            }
            if disk(locked.ready())? != Some(config) {
                continue;
            }
            #[cfg(feature = "boot-lab")]
            eprintln!("wake ready {} {}", now(), config.policy.name());
            trace::record(Milestone::Awake);
        }
        let checkpoint = wake.map(|(_, state)| state).unwrap_or_default();
        let Some(parked) = session(locked, config, checkpoint)? else {
            return Ok(());
        };
        wake = Some((config, parked));
    }
}

fn session(locked: Locked, config: Config, wake: startup::Wake) -> Result<Option<startup::Wake>> {
    fn finished(g: Guard) -> Result<Option<startup::Wake>> {
        g.join_exit()?;
        Ok(None)
    }
    // The child independently acquires the lock and revalidates the
    // receipt and the staged image. No decision crosses this handoff.
    let (_stage, mut g, tv) = startup_pair(locked, Guard::start_owner_pending)?;
    // Sample once while the owner verifies the staged files. The sample is
    // read-only. No ticket goes out before readiness and policy agreement.
    let mut listener = startup::Listener::since(config.policy, wake);
    let mut initial = listener.sample(&tv)?;
    g.expect("ready", 9500)?;
    g.send("begin")?;
    let mode = g.reply(3000)?;
    if mode == "skipped" {
        return finished(g);
    }
    check(Policy::parse(&mode)? == config.policy, "policy changed")?;
    syslog::detail(
        "listener",
        format_args!(
            "policy={} cycle={}",
            config.policy.name(),
            config.cycle.name()
        ),
    );
    trace::record(Milestone::Listening);
    // Prepare the passive reader before returning to HDMI in either mode.
    // No UI failure can authorize, suppress or prolong an audio session.
    let panel = app::badge::Panel::start()
        .inspect_err(|why| syslog::reason("panel_failed", why))
        .ok();
    let mut next = 0;
    loop {
        if now() >= next {
            g.send("tick")?;
            match g.reply(12_000)?.as_str() {
                "stopped" => return finished(g),
                "listening" => next = now() + 1_000_000,
                _ => return Err("unexpected launcher state"),
            }
        }
        let candidate = match initial.take() {
            Some(c) => c,
            None => match listener.sample(&tv)? {
                Some(c) => c,
                None => {
                    sleep(100);
                    continue;
                }
            },
        };
        #[cfg(feature = "boot-lab")]
        candidate.describe("controller");
        let attempt = now();
        g.send(&format!("check {}", startup::Tv::ticket(&candidate)?))?;
        match g.reply(22_000)?.as_str() {
            "stopped" => return finished(g),
            "changed" => {
                sleep(250);
                continue;
            }
            "audited" => (),
            _ => return Err("launcher audit failed"),
        }
        tv.verify(&candidate)?;
        g.send("confirmed")?;
        let ack = g.reply(17_000)?;
        let id = ack
            .strip_prefix("active ")
            .and_then(|s| s.parse::<u64>().ok())
            .filter(|n| *n != 0)
            .ok_or("no resident identity")?;
        trace::record(Milestone::Loaded);
        #[cfg(feature = "boot-lab")]
        eprintln!("active {} {id}", now());
        startup::resume(&tv, &candidate, id)?;
        trace::record(Milestone::Verified);
        syslog::detail(
            "activation",
            format_args!(
                "policy={} elapsed_ms={}",
                config.policy.name(),
                now().saturating_sub(attempt) / 1000
            ),
        );
        let resident = now();
        let mut cadence = power::Cadence::for_cycle(config.cycle);
        #[cfg(feature = "boot-lab")]
        candidate.describe("resident");
        loop {
            g.send("tick")?;
            match g.reply(20_000)?.as_str() {
                "stopped" => return finished(g),
                "standby-released" if config.cycle == Cycle::Recurring => {
                    let floor = now();
                    g.send("ack-standby")?;
                    match g.reply(8500)?.as_str() {
                        "parked" => {
                            g.join_exit()?;
                            return Ok(Some(startup::Wake::parked(&candidate, resident, floor)));
                        }
                        "stopped" => return finished(g),
                        _ => return Err("unexpected standby handoff"),
                    }
                }
                reply @ ("resident" | "draining" | "settling") => {
                    syslog::detail(
                        "supervision",
                        format_args!("policy={} phase={reply}", config.policy.name()),
                    );
                    if reply != "settling" {
                        if let Some(panel) = &panel {
                            panel.sample(if reply == "resident" { id } else { 0 });
                        }
                    }
                    cadence.wait(reply == "settling")
                }
                _ => return Err("resident owner lost"),
            }
        }
    }
}

pub(super) fn dispatch(mode: &str) -> Result<()> {
    let args: Vec<_> = std::env::args().skip(2).collect();
    match (mode, args.as_slice()) {
        #[cfg(feature = "boot-lab")]
        ("--c5-launch-lab-owner", []) => boot_lab::child(),
        #[cfg(feature = "boot-lab")]
        ("--c5-launch-observe", []) => trial::observe(),
        #[cfg(feature = "boot-lab")]
        ("--c5-launch-observe-owner", []) => trial::observer(),
        #[cfg(feature = "boot-lab")]
        ("--c5-launch-trial", []) => trial::bounded(Cycle::Once),
        #[cfg(all(feature = "boot-lab", feature = "event-startup"))]
        ("--c5-launch-pair", []) => trial::bounded(Cycle::Recurring),
        #[cfg(feature = "boot-lab")]
        ("--c5-launch-test-interruption", []) => trial::interrupt(),
        ("--c5-launch", []) => supervise().inspect_err(|e| syslog::reason("supervisor_failed", e)),
        ("--c5-launch-owner", []) => {
            owner_main().inspect_err(|e| syslog::reason("owner_detail_failed", e))
        }
        ("--c5-launch-arm", [mode, cycle]) => prepare(Config::parse(mode, cycle)?, || Ok(())),
        ("--c5-launch-stop", []) => disk(store()?.signal(Request::Stop)),
        ("--c5-launch-disable", []) => disable(),
        ("--c5-launch-retire", []) => restore(&disk(store()?.lock())?),
        ("--c5-launch-status", []) => {
            let d = store()?;
            let state = disk(d.status())?
                .map(|(k, c)| json!({"phase":k,"mode":c.policy.name(),"cycle":c.cycle.name()}));
            report(&json!({"receipt":state,"request":format!("{:?}",disk(d.request())?)}))
        }
        _ => Err("invalid launcher arguments"),
    }
}

#[cfg(test)]
mod tests;
