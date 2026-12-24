//! The fixed local interface for the TV app. Only install consumes
//! a staged pair. No operation accepts a path, command, address or image.
use super::*;
use std::fs::File;
use std::path::Path;
use std::process::{Command, Stdio};
pub(super) mod badge;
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
const HBC: &str = "/var/luna/preferences/webosbrew_failsafe";

fn ram_ready() -> bool {
    File::open("/tmp")
        .ok()
        .and_then(|d| rustix::fs::fstatfs(d).ok())
        .is_some_and(|s| s.f_type == 0x01021994)
}
fn production() -> Result<()> {
    check(
        cfg!(feature = "event-startup") && !cfg!(feature = "boot-lab"),
        "production event build required",
    )?;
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
    // The short lived entry exits immediately. Homebrew must never wait for
    // a soundtrack or inherit a pipe held open by the playback controller.
    drop(child);
    Ok(())
}
// Homebrew calls the fixed executable with no arguments. Never create
// permission, force a restart, or modify Homebrew's own failsafe marker.
pub(in crate::device) fn boot() -> Result<()> {
    let l = Layout::system();
    check(
        disk(std::env::current_exe())? == l.job && Path::new(HBC).is_file(),
        "not the startup entry",
    )?;
    let _lock = trusted_disk(&l)?;
    l.verify(&self_bytes()?)?;
    disk(std::env::set_current_dir(&l.root))?;
    let d = store()?;
    if disk(d.status())?.is_some() {
        spawn(&l)?;
    }
    Ok(())
}
fn worker(l: &Layout) -> Result<()> {
    production()?;
    check(
        disk(std::env::current_exe())? == l.installed_exe()
            && disk(std::env::current_dir())? == l.root,
        "installed controller only",
    )?;
    l.verify(&self_bytes()?)?;
    // A previous interruption may need a rollback, even if the audio
    // path is not yet usable. Only new activations need the TV identity.
    let d = store()?;
    if matches!(disk(d.status())?, Some(("armed", _))) && disk(d.request())? == Request::Run {
        support::target()?;
        system()?;
        package::verify()?;
    }
    let outcome = supervise();
    if disk(d.request())? == Request::Disable {
        // The manager may already have completed the transaction.
        if let Ok(lock) = d.lock() {
            if disk(lock.request())? == Request::Disable {
                restore(&lock)?;
            }
        }
    }
    outcome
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
        (Some("spent"), true, false) => "starting_or_releasing",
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
    let driver = owner()? != 0;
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
    Ok(
        json!({"installed":true,"state":lifecycle(receipt.map(|r|r.0),request,busy,driver),
        "mode":receipt.map(|(_,c)|c.policy.name()), "driverPresent":driver,
        "hdmiInput":format, "activation":"event","needsQuiet":request==Request::Disable && busy}),
    )
}
fn enable(l: &Layout, mode: &str) -> Result<Value> {
    let policy = Policy::parse(mode)?;
    check(
        disk(std::env::current_exe())? == l.installed_exe(),
        "enable from installed release",
    )?;
    let d = store()?;
    let c = Config {
        policy,
        cycle: Cycle::Recurring,
    };
    check(
        disk(d.status())?.is_none() && disk(d.request())? == Request::Run,
        "disable and finish restoration first",
    )?;
    support::target()?;
    if let Err(e) = prepare(c, standalone::enable_installed) {
        // A failed setup may have saved the model key. Reconcile owned
        // pending state now, retaining the evidence if verification fails.
        if matches!(disk(d.status())?, Some(("pending", _))) {
            disk(d.signal(Request::Disable))?;
            restore(&disk(d.lock())?)?;
        }
        return Err(e);
    }
    trace::record(Milestone::Enabled);
    if let Err(e) = spawn(l) {
        disk(d.signal(Request::Disable))?;
        restore(&disk(d.lock())?)?;
        return Err(e);
    }
    Ok(json!({"state":"armed","mode":policy.name(),"startup":"requested"}))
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
        disk(d.signal(Request::Disable))?;
        trace::record(Milestone::DisableRequested);
    }
    let lock = match d.lock() {
        Ok(guard) => guard,
        Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
            return Ok(json!({"state":"disabling","complete":false,"retryAfterQuiet":true}))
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
        ("syslog", 2)
        | ("enable", 2)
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
        // Administrator-only, separate from the fixed, argument-free LS2
        // methods. Do not include the destination in support reports.
        "syslog" => {
            check(
                installed == app && disk(std::env::current_exe())? == l.installed_exe(),
                "installed controller only",
            )?;
            l.verify(&app)?;
            if args[1] != "status" {
                d.configure_syslog(&args[1])
                    .map_err(|_| "invalid or existing syslog endpoint")?;
                if args[1] != "off" {
                    syslog::detail("forwarding", format_args!("action=enabled"));
                }
            }
            Ok(json!({"syslogEnabled":d.syslog_target().is_some()}))
        }
        "receipt" => {
            let state =
                disk(d.status())?.map(|(phase, c)| json!({"phase":phase,"mode":c.policy.name()}));
            Ok(
                json!({"installation":l.manifest(&installed,&original),"activation":state,
                "filesMatch":l.verify(&installed).is_ok()}),
            )
        }
        "install" | "status" => {
            let mut value = status(d)?;
            value["activationRequested"] = json!(false);
            value["sameRelease"] = json!(app == installed);
            value["filesMatch"] = json!(l.verify(&installed).is_ok());
            value["canRequestRestore"] = json!(true);
            Ok(value)
        }
        "enable" => {
            check(installed == app, "restore previous release first")?;
            l.verify(&app)?;
            disk(std::env::set_current_dir(&l.root))?;
            enable(&l, &args[1])
        }
        "disable" | "uninstall" => retire_owned(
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
            if reply["retryAfterQuiet"] == true {
                reply["waitReason"] = json!(startup::release_progress());
            }
            reply
        }),
        _ => Err("unsupported operation"),
    }
}
pub(in crate::device) fn dispatch() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(2).collect();
    if matches!(args.as_slice(),[v] if v=="guard-preload") {
        return badge::preload_guard();
    }
    if matches!(args.as_slice(),[v] if v=="run") {
        let result = worker(&Layout::system());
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
mod tests {
    use super::*;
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
            vec!["enable"],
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
