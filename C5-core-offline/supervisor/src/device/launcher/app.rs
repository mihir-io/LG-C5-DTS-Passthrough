//! The fixed local interface for the TV app. Only install consumes
//! a staged pair. No operation accepts a path, command, address or image.
use super::*;
use std::fs::File;
use std::path::Path;
use std::process::{Command, Stdio};
pub(super) mod badge;
pub(super) mod boot;
pub(super) fn restore_boot(lock: &Locked) -> std::io::Result<()> {
    match restore_installed() {
        Err(e) if e.to_string() == "HDMI restoration pending" => {
            support::target().map_err(std::io::Error::other)?;
            standalone::withdraw_boot(|| matches!(lock.request(), Ok(Request::Disable)))
                .map_err(std::io::Error::other)
        }
        other => other,
    }
}
pub(in crate::device) use boot::homebrew_start;
mod files;
mod model;
mod sound;
// Only called under the install and activation locks during a foreground
// restore. Reuse the checklist's single-key writer and readback checks.
pub(in crate::device) fn reconnect_return(guard: impl FnOnce() -> Result<()>) -> Result<()> {
    sound::reconnect(guard)
}
mod support;
pub(super) fn restore_installed() -> std::io::Result<()> {
    let l = Layout::system();
    let read = || -> Result<String> {
        let image = l.installed_release()?;
        check(self_bytes()? == image, "controller changed")?;
        l.original(&image)
    };
    model::restore(&read().map_err(std::io::Error::other)?, None)
}
use files::Layout;

pub(super) const BASE: &str = "/var/lib/webosbrew";
const JOBS: &str = "/var/lib/webosbrew/init.d";

fn ram_ready() -> bool {
    File::open("/tmp")
        .ok()
        .and_then(|d| rustix::fs::fstatfs(d).ok())
        .is_some_and(|s| s.f_type == 0x01021994)
}
fn production() -> Result<()> {
    check(
        rustix::process::geteuid().is_root() && ram_ready(),
        "local TV service required",
    )
}
fn trusted_disk(l: &Layout) -> Result<Exclusive> {
    production()?;
    let lock = l.lock()?;
    check(
        disk(rustix::fs::fstatfs(&lock.0).map_err(Into::into))?.f_type == 0xef53,
        "unqualified storage",
    )?;
    Ok(lock)
}
fn self_bytes() -> Result<Vec<u8>> {
    raw("/proc/self/exe", 4_000_000)
}
fn spawn(l: &Layout) -> Result<()> {
    let child = Command::new(l.installed_exe())
        .args(["--c5-app", "run"])
        .env_clear()
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .env("LANG", "C")
        .current_dir(&l.root)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "start supervisor")?;
    drop(child);
    Ok(())
}
fn worker(l: &Layout, boot: Option<boot::Window>) -> Result<()> {
    production()?;
    check(
        disk(std::env::current_exe())? == l.installed_exe()
            && disk(std::env::current_dir())? == l.root,
        "installed controller only",
    )?;
    let locked = disk(store()?.lock())?;
    check(
        disk(locked.ready())? == Some(MANUAL),
        "manual enable required",
    )?;
    l.verify(&self_bytes()?)?;
    package::verify()?;
    support::target()?;
    system()?;
    let lease = disk(locked.claim(MANUAL, |_| Ok(())))?;
    disk(std::env::set_current_dir(l.root.join("bin")))?;
    polling::run(&lease, boot)
}

fn lifecycle(phase: Option<&str>, veto: Request, busy: bool, driver: bool) -> &'static str {
    if veto == Request::Disable {
        return if busy || driver {
            "disabling"
        } else {
            "restore_pending"
        };
    }
    match (phase, busy, driver) {
        (None, false, false) => "disabled",
        (Some("spent"), true, true) => "loaded",
        (Some("spent"), true, false) => "waiting",
        (Some("armed"), true, false) => "waiting",
        (Some("armed"), false, false) => "armed",
        (Some("pending" | "spent"), false, false) => "recovery_required",
        _ => "check_required",
    }
}
fn status(d: Store) -> Result<Value> {
    let receipt = disk(d.status())?;
    let request = disk(d.request())?;
    let busy = disk(d.busy())?;
    let id = owner()?;
    let driver = id != 0;
    let mut phase = lifecycle(receipt.map(|r| r.0), request, busy, driver);
    if phase == "loaded" && !matches!(polling::healthy(id), Ok(true)) {
        phase = "waiting";
    }
    let input = Frame::input().ok();
    let format = input.as_ref().and_then(|f| {
        if !Frame::has_clock(f) {
            return None;
        }
        match f[2].as_str() {
            "PCM" => Some("pcm"),
            "DTS" => Some("dts"),
            "DTS_HD" => Some("dts_hd"),
            "AC3" | "EAC3" | "AC4" | "MAT" | "TRUEHD" => Some("dolby"),
            _ => None,
        }
    });
    Ok(json!({"installed":true,"state":phase,
        "mode":receipt.map(|(_,c)|c.policy.name()), "driverPresent":driver,
        "hdmiInput":format, "activation":"manual", "pollIntervalMs":2000, "canResume":matches!(receipt,Some(("spent",MANUAL))) && !busy && !driver && request==Request::Run && model()==Ok(profile::TRIAL.to_owned()),"releasePending":request==Request::Disable && busy}))
}
fn authorize(l: &Layout) -> Result<()> {
    check(
        disk(std::env::current_exe())? == l.installed_exe(),
        "enable from installed release",
    )?;
    let d = store()?;
    let c = MANUAL;
    support::target()?;
    system()?;
    let request = disk(d.request())?;
    let prior = disk(d.status())?;
    check(
        request == Request::Run && !disk(d.busy())? && absent()? && owner()? == 0,
        "restore first",
    )?;
    if matches!(prior, Some(("spent" | "armed", MANUAL))) {
        // Explicit Enable or an authenticated Homebrew invocation can resume.
        // A reboot removed the live driver. Its receipt still owns the saved setting.
        let lock = disk(store()?.lock())?;
        model_ok(true)?;
        driver::references()?;
        package::verify()?;
        disk(lock.resume_manual())?;
    } else if let Err(e) = prepare(c) {
        // A failed setup may have saved the model key. Reconcile owned
        // pending state now, retaining the evidence if verification fails.
        if matches!(disk(d.status())?, Some(("pending", _))) {
            disk(d.signal(Request::Disable))?;
            restore(&disk(d.lock())?)?;
        }
        return Err(e);
    }
    Ok(())
}
fn enable(l: &Layout) -> Result<Value> {
    authorize(l)?;
    let d = store()?;
    // Keep the app in the foreground and the worker stopped until the
    // entire HDMI transaction, including return audio, is confirmed.
    {
        let lock = disk(store()?.lock())?;
        check(
            disk(lock.ready())? == Some(MANUAL),
            "manual enable required",
        )?;
        if let Err(e) = standalone::switch_all(&lock, true) {
            syslog::reason("switch_failed", e);
            disk(d.signal(Request::Disable))?;
            restoration(model::restore(&l.original(&self_bytes()?)?, Some(&lock)))?;
            restoration(lock.retire(|| Ok(())))?;
            return Err("HDMI enable not confirmed");
        }
    }
    trace::record(Milestone::Enabled);
    if let Err(e) = spawn(l) {
        disk(d.signal(Request::Disable))?;
        restore(&disk(d.lock())?)?;
        return Err(e);
    }
    Ok(json!({"state":"armed","mode":"manual","monitor":"requested"}))
}
fn restoration(r: std::io::Result<()>) -> Result<()> {
    r.map_err(|e| match e.to_string().as_str() {
        "HDMI restoration pending" => "HDMI restoration pending",
        "eARC restoration pending" => "eARC restoration pending",
        "model restoration not confirmed" => "model restoration not confirmed",
        _ => "launcher lock or state check failed",
    })
}

// Keep the lock through final removal. A caller can repeat this operation
// after an ordinary package reinstall, without activating any audio code.
fn retire_owned(
    d: Store,
    idle: impl FnOnce() -> Result<()>,
    revert: impl FnOnce(&Locked) -> std::io::Result<()>,
    finish: impl FnOnce() -> Result<()>,
    remove: bool,
) -> Result<Value> {
    let owns_activation = disk(d.status())?.is_some();
    if owns_activation || disk(d.request())? != Request::Run {
        disk(d.disable_from_app())?;
        trace::record(Milestone::DisableRequested);
    }
    // Give the notified worker a short opportunity to release the lease.
    // A busy owner still returns the usual incomplete response to the UI.
    let lock = match d.lock_for_release(std::time::Duration::from_millis(750)) {
        Ok(guard) => guard,
        Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
            return Ok(json!({"state":"disabling","complete":false,"retryRelease":true}))
        }
        Err(_) => return Err("state lock"),
    };
    idle()?;
    // Only this explicit operation can authorize a return-port refresh.
    // Verify even if the background worker has already cleared activation.
    // A failed verification must keep the disable veto and the receipt.
    restoration(revert(&lock))?;
    if disk(lock.request())? == Request::Disable {
        restoration(lock.retire(|| Ok(())))?;
    }
    check(
        disk(lock.request())? == Request::Run && disk(lock.ready())?.is_none(),
        "still enabled",
    )?;
    badge::cleanup();
    if remove {
        finish()?;
    }
    Ok(
        json!({"state":if remove {"removed"} else {"disabled"},"complete":true,
        "hdmiProfilesVerified":true}),
    )
}
fn preflight() -> Result<String> {
    production()?;
    support::target()?;
    driver::references()?;
    model_ok(false)?;
    let original = model()?;
    check(original == "TrueHD", "model changed during preflight")?;
    Ok(original)
}
fn syslog_action(d: &Store, arg: &str) -> Result<Value> {
    if let Some(target) = arg.strip_prefix("test:") {
        let current = d.syslog_target().ok_or("syslog is off")?;
        check(current.to_string() == target, "syslog settings changed")?;
        syslog::test_message(current).map_err(|_| "syslog send failed")?;
    } else if arg != "status" {
        d.configure_syslog(arg)
            .map_err(|_| "syslog settings rejected")?;
        if d.syslog_target().is_some() {
            syslog::detail("forwarding", format_args!("action=enabled"));
        }
    }
    let settings = d.syslog_settings().map_err(|_| "syslog read failed")?;
    Ok(json!({"syslogEnabled":settings.is_some_and(|(_,on)|on),
              "syslogEndpoint":settings.map(|(addr,_)|addr.to_string())}))
}

fn manage(args: &[String]) -> Result<Value> {
    let verb = args
        .first()
        .map(String::as_str)
        .ok_or("missing operation")?;
    match (verb, args.len()) {
        ("support", 1) => return Ok(support::export()),
        ("sound", 2) => return sound::command(&args[1]),
        ("prepare-badges", 1) => return badge::prepare_inputs(),
        ("badge", 2) if matches!(args[1].as_str(), "1" | "2" | "3" | "4") => {
            return badge::open_input(&args[1])
        }
        ("check", 1) => {
            let r = preflight();
            return Ok(
                json!({"eligible":r.is_ok(),"reason":r.err(),"scope":"device","supportAvailable":true}),
            );
        }
        ("verbose", 2) => {
            production()?;
            return trace::command(&args[1]);
        }
        ("boot-on" | "boot-off", 1)
        | ("syslog", 2)
        | ("enable", 1)
        | ("install" | "status" | "receipt" | "disable" | "uninstall", 1) => (),
        _ => return Err("unsupported operation or arguments"),
    }
    let l = Layout::system();
    let _installer = trusted_disk(&l)?;
    if verb == "install" && !l.present()? {
        let original = preflight()?;
        let pair = files::source()?;
        l.install(&pair, &original)?;
        return Ok(json!({"installed":true,"activationRequested":false}));
    }
    let app = self_bytes()?;
    if !l.present()? {
        if verb == "uninstall" {
            check(absent()? && owner()? == 0, "driver still present")?;
            // An idempotent retry without a receipt can verify, never
            // authorize a change to an unowned model or input.
            standalone::verify_restored().map_err(|_| "HDMI restoration pending")?;
            l.remove(&app)?;
            trace::command("clear")?;
            return Ok(json!({"state":"removed","complete":true,"hdmiProfilesVerified":true}));
        }
        check(verb == "status", "install first")?;
        let residual = l.residual()?;
        return Ok(
            json!({"installed":false,"state":if residual {"check_required"}else{"not_installed"}}),
        );
    }
    // The installed controller can belong to an earlier package revision.
    // Only inspect it as data. Never launch it from a replacement version.
    let installed = l.installed_release()?;
    let original = l.original(&installed)?;
    let d = store_for(&l.root, &installed)?;
    match verb {
        "boot-on" | "boot-off" => {
            let on = verb == "boot-on";
            if on {
                check(installed == app, "restore previous release first")?;
                l.verify(&app)?;
                support::target()?;
                system()?;
                check(
                    disk(d.request())? == Request::Run
                        && matches!(disk(d.status())?, None | Some(("spent" | "armed", MANUAL))),
                    "restore first",
                )?;
                boot::prerequisites()?;
            }
            l.set_hook(&installed, on)?;
            if on {
                if let Err(e) = boot::prerequisites() {
                    l.set_hook(&installed, false)?;
                    return Err(e);
                }
            }
            syslog::detail("boot_setting", format_args!("enabled={}", u8::from(on)));
            Ok(json!({"startOnBoot":on}))
        }
        // Administrator-only, separate from the fixed, argument-free LS2
        // methods. Do not include the destination in support reports.
        "syslog" => {
            check(
                installed == app && disk(std::env::current_exe())? == l.installed_exe(),
                "installed controller only",
            )?;
            l.verify(&app)?;
            syslog_action(&d, &args[1])
        }
        "receipt" => {
            let state =
                disk(d.status())?.map(|(phase, c)| json!({"phase":phase,"mode":c.policy.name()}));
            Ok(
                json!({"installation":l.manifest(&installed,&original),"activation":state,
                "filesMatch":l.verify(&installed).is_ok(),"startOnBoot":l.hook(&installed)==Ok(true)}),
            )
        }
        "install" | "status" => {
            let forwarding = d.syslog_target().is_some();
            let mut value = status(d)?;
            value["syslogEnabled"] = json!(forwarding);
            value["activationRequested"] = json!(false);
            value["sameRelease"] = json!(app == installed);
            value["filesMatch"] = json!(l.verify(&installed).is_ok());
            value["startOnBoot"] = json!(l.hook(&installed) == Ok(true));
            value["bootBlock"] = json!(boot::prerequisites().err());
            value["canRequestRestore"] = json!(true);
            Ok(value)
        }
        "enable" => {
            check(installed == app, "restore previous release first")?;
            l.verify(&app)?;
            disk(std::env::set_current_dir(&l.root))?;
            enable(&l)
        }
        "disable" | "uninstall" => {
            l.set_hook(&installed, false)?;
            retire_owned(
                d,
                || check(absent()? && owner()? == 0, "driver still present"),
                |lock| model::restore(&original, Some(lock)),
                || {
                    trace::command("clear")?;
                    l.remove(&installed)
                },
                verb == "uninstall",
            )
            .map(|mut reply| {
                if reply["retryRelease"] == true {
                    reply["waitReason"] = json!(startup::release_progress());
                }
                reply
            })
        }
        _ => Err("unsupported operation"),
    }
}
pub(in crate::device) fn dispatch() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(2).collect();
    if matches!(args.as_slice(),[v] if v=="guard-preload") {
        return badge::preload_guard();
    }
    if matches!(args.as_slice(),[v] if v=="boot-run") {
        let result = boot::start_worker();
        if let Err(e) = result {
            syslog::reason("boot_failed", e);
        }
        return result;
    }
    if matches!(args.as_slice(),[v] if v=="run") {
        let result = worker(&Layout::system(), None);
        if let Err(reason) = result {
            syslog::reason("worker_failed", reason);
        }
        trace::record(if result.is_ok() {
            Milestone::Stopped
        } else {
            Milestone::Refused
        });
        return result;
    }
    let begin = now();
    let operation = args
        .first()
        .map(String::as_str)
        .filter(|v| {
            matches!(
                *v,
                "status"
                    | "boot-on"
                    | "boot-off"
                    | "enable"
                    | "disable"
                    | "install"
                    | "uninstall"
                    | "sound"
                    | "syslog"
                    | "receipt"
                    | "support"
                    | "trace"
            )
        })
        .unwrap_or("other");
    match manage(&args) {
        Ok(data) => {
            let phase = data["state"].as_str().unwrap_or("ok");
            let policy = data["mode"].as_str().unwrap_or("none");
            syslog::detail(
                "manager",
                format_args!(
                    "action={operation} phase={phase} policy={policy} elapsed_ms={}",
                    now().saturating_sub(begin) / 1000
                ),
            );
            report(&data)
        }
        Err(reason) => {
            syslog::reason("manager_failed", reason);
            report(&json!({"ok":false,"reason":reason}))?;
            Err("management operation declined")
        }
    }
}

#[cfg(test)]
#[test]
fn syslog_test_is_only_sent_to_an_explicit_active_endpoint() {
    use std::net::UdpSocket;
    let scratch = super::tests::Scratch::new();
    let d = scratch.open();
    let socket = UdpSocket::bind("127.0.0.1:0").unwrap();
    let addr = socket.local_addr().unwrap().to_string();
    let call = |verb: &str| syslog_action(&d, &format!("{verb}:{addr}"));
    let saved = call("save").unwrap();
    assert_eq!(saved["syslogEndpoint"], addr);
    assert_eq!(saved["syslogEnabled"], false);
    assert!(call("test").is_err());
    assert_eq!(call("start").unwrap()["syslogEnabled"], true);
    assert!(syslog_action(&d, "test:127.0.0.1:1").is_err());
    call("test").unwrap();
    socket
        .set_read_timeout(Some(std::time::Duration::from_secs(1)))
        .unwrap();
    let mut buf = [0; 512];
    let n = socket.recv(&mut buf).unwrap();
    let line = std::str::from_utf8(&buf[..n]).unwrap();
    assert!(line.contains(" syslog_test ") && !line.contains("127.0.0.1"));
    assert_eq!(syslog_action(&d, "pause").unwrap()["syslogEnabled"], false);
    assert!(call("test").is_err());
    socket.set_nonblocking(true).unwrap();
    assert_eq!(
        socket.recv(&mut buf).unwrap_err().kind(),
        std::io::ErrorKind::WouldBlock
    );
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn manager_replays_three_owner_exit_costs_without_a_second_disable() {
        use crate::device::launcher::tests::{config, Scratch};
        use std::thread;
        use std::time::{Duration, Instant};
        // Captured release marker -> worker stop (2026-12-28, HDMI 3).
        // Only this cost is simulated. The file, notification, exclusive
        // lock, disable handling and receipt lifecycle are the real ones.
        for release_ms in [190, 264, 211] {
            let s = Scratch::new();
            s.arm(config());
            let lease = s.lock().claim(config(), |_| Ok(())).unwrap();
            let receipt = s.open();
            thread::scope(|scope| {
                let mut wait = lease.waiter();
                let start = Instant::now();
                let job = scope.spawn(|| {
                    retire_owned(
                        receipt,
                        || Ok(()),
                        |lock| {
                            assert_eq!(lock.request()?, Request::Disable);
                            assert!(s.open().busy()?);
                            Ok(())
                        },
                        || panic!("disable never uninstalls"),
                        false,
                    )
                });
                wait(Duration::from_secs(2));
                assert!(lease.manual_disable().unwrap());
                thread::sleep(Duration::from_millis(release_ms));
                drop(wait);
                lease.clean_exit().unwrap();
                let reply = job.join().unwrap().unwrap();
                assert_eq!(reply["complete"], true);
                assert_eq!(reply["state"], "disabled");
                assert_eq!(s.open().request().unwrap(), Request::Run);
                assert_eq!(s.open().status().unwrap(), None);
                eprintln!(
                    "replayed release {release_ms}ms, through lock handoff: {:?}",
                    start.elapsed()
                );
            });
        }
    }

    #[test]
    fn command_surface_is_closed() {
        for args in [
            vec![],
            vec!["run"],
            vec!["guard-preload"],
            vec!["prepare-badges", "1"],
            vec!["badge", "5"],
            vec!["badge", "2", "1"],
            vec!["install", "extra"],
            vec!["support", "/tmp/name"],
            vec!["sound"],
            vec!["sound", "read", "extra"],
            vec!["sound", "volume"],
            vec!["uninstall", "force"],
            vec!["enable", "power-on"],
            vec!["enable", "first-stream"],
            vec!["shell"],
        ] {
            assert!(manage(&args.into_iter().map(String::from).collect::<Vec<_>>()).is_err());
        }
    }
    #[test]
    fn ambiguous_or_aborted_is_never_reported_as_safe() {
        for phase in ["pending", "spent"] {
            assert_eq!(
                lifecycle(Some(phase), Request::Run, false, false),
                "recovery_required"
            );
        }
        assert_eq!(
            lifecycle(Some("armed"), Request::Run, true, false),
            "waiting"
        );
        assert_eq!(
            lifecycle(Some("armed"), Request::Run, true, true),
            "check_required"
        );
        assert_eq!(lifecycle(Some("spent"), Request::Run, true, true), "loaded");
        assert_eq!(
            lifecycle(Some("spent"), Request::Disable, true, true),
            "disabling"
        );
        assert_eq!(lifecycle(None, Request::Run, false, false), "disabled");
    }
}
