//! A single owner. A slow device call can delay one pass,
//! never start a second writer or queue a burst of catch-up polls.
use super::*;
use startup::ReleaseMode;
use std::time::{Duration, Instant};
const PERIOD: Duration = Duration::from_secs(2);

const HEALTH: [(&str, u64); 12] = [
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
];
fn ready(c: &crate::Stats) -> bool {
    HEALTH.iter().all(|(key, value)| c.get(*key) == Some(value))
}
fn read_health() -> Result<crate::Stats> {
    HEALTH
        .into_iter()
        .map(|(key, _)| {
            Ok((
                key.to_owned(),
                number(&format!("/sys/module/earc_route/parameters/{key}"))?,
            ))
        })
        .collect()
}
pub(super) fn healthy(id: u64) -> Result<bool> {
    check(
        id != 0 && owner()? == id && text("/sys/module/earc_route/initstate")?.trim() == "live",
        "driver changing",
    )?;
    let c = read_health()?;
    syslog::counters(&c);
    check(owner()? == id, "driver changed")?;
    Ok(ready(&c))
}

#[derive(Debug, PartialEq)]
enum Action {
    Load,
    Keep,
    Replace,
}
fn decide(
    present: u64,
    installed: Option<u64>,
    health: impl FnOnce() -> Result<bool>,
) -> Result<Action> {
    if present == 0 {
        return Ok(Action::Load);
    }
    check(installed == Some(present), "unowned module")?;
    Ok(if health()? {
        Action::Keep
    } else {
        Action::Replace
    })
}
fn release(slot: &mut Option<startup::Instance>, mode: ReleaseMode) -> Result<()> {
    let id = owner()?;
    match slot {
        Some(instance) if id == 0 || id == instance.id => instance.release(mode)?,
        None if id == 0 => (),
        _ => return Err("unowned module"),
    }
    check(owner()? == 0 && absent()?, "module still present")?;
    *slot = None;
    Ok(())
}

enum Driver {
    Loaded(u64),
    Ready(u64),
}
fn dsp_ok() -> Result<()> {
    check(
        number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0,
        "DSP reset",
    )
}
fn ensure(slot: &mut Option<startup::Instance>, allowed: &impl Fn() -> bool) -> Result<Driver> {
    let id = owner()?;
    let instance = slot.as_ref();
    let action = decide(id, instance.map(|v| v.id), || {
        Ok(healthy(id)? && instance.is_some_and(|v| v.verified()))
    })?;
    dsp_ok()?;
    if action == Action::Keep {
        return Ok(Driver::Ready(id));
    }
    check(allowed(), "load cancelled")?;
    if action == Action::Replace {
        release(slot, ReleaseMode::Guarded)?;
    }
    check(absent()? && allowed(), "another driver present or stopped")?;
    if model()? == "TrueHD" && allowed() {
        profile::to_model(true)?;
    }
    *slot = None;
    startup::load(slot, allowed)?;
    let v = slot.as_ref().ok_or("load incomplete")?;
    check(v.verified() && healthy(v.id)?, "driver not ready")?;
    trace::record(Milestone::Loaded);
    Ok(Driver::Loaded(v.id))
}

#[derive(Debug, PartialEq, Clone, Copy)]
enum Step {
    Verified,
    Pending,
    Stopped,
}

fn scan<T>(
    mut read: impl FnMut() -> T,
    driver: impl FnOnce() -> Result<Driver>,
    repair: impl FnOnce(&T, u64, bool) -> Result<bool>,
) -> Result<Step> {
    let data = read();
    let verified = match driver()? {
        Driver::Ready(id) => repair(&data, id, false)?,
        // Even an apparently identical inode may represent a replacement.
        // Discard both the pre-load images and earlier proof.
        Driver::Loaded(id) => repair(&read(), id, true)?,
    };
    Ok(if verified {
        Step::Verified
    } else {
        Step::Pending
    })
}

fn active() -> Result<()> {
    let v = luna("power", json!({}))?;
    check(
        v["state"] == "Active" && v.get("processing").is_none(),
        "power changing",
    )
}
// A verification retry is part of the same transaction, however long it
// takes. Only explicit success returns to the ordinary watchdog schedule.
// The delays pace I/O. They cannot authorize a transition or another HPD.
fn cycle(mut step: impl FnMut() -> Step, mut wait: impl FnMut(Duration)) -> Step {
    let mut recovering = false;
    loop {
        match step() {
            Step::Stopped => return Step::Stopped,
            Step::Verified => {
                if recovering {
                    syslog::detail("recovery_verified", format_args!("ports=4 driver=1"));
                }
                return Step::Verified;
            }
            Step::Pending => {
                if !recovering {
                    syslog::detail("recovery_pending", format_args!("verified=0"));
                    recovering = true;
                }
                wait(PERIOD);
            }
        }
    }
}

pub(super) fn run(lease: &state::Lease, boot: Option<app::boot::Window>) -> Result<()> {
    let allowed = || matches!(lease.request(), Ok(Request::Run));
    let stop_mode = || match lease.manual_disable() {
        Ok(true) => ReleaseMode::Manual,
        _ => ReleaseMode::Guarded,
    };
    let mut slot = None;
    if let Some(window) = boot {
        // A boot attempt has to finish while the Homebrew job is waiting.
        // Do not let an idle graph defer first insertion past its protection.
        let mut ready = false;
        while allowed() && window.valid() && !window.expired() {
            let permitted = || allowed() && window.valid() && !window.expired();
            match active().and_then(|_| ensure(&mut slot, &permitted)) {
                Ok(_) => {
                    ready = true;
                    break;
                }
                Err(e) => {
                    syslog::reason("boot_waiting", e);
                    if slot.is_some() {
                        break;
                    }
                    std::thread::sleep(PERIOD);
                }
            }
        }
        if !ready || !allowed() || !window.complete() {
            syslog::reason("boot_failed", "driver not confirmed");
            // Keep the owner alive for a safe release even after a failed
            // post-insertion audit. Never enter the normal retry loop.
            let _ = lease.cancel_boot();
            while slot.is_some() {
                if release(&mut slot, stop_mode()).is_ok() {
                    break;
                }
                std::thread::sleep(PERIOD);
            }
            // Withdraw owned offers on ordinary source ports. A protected
            // return link or unconfirmed restore remains visible in the UI.
            if lease.rollback_boot().is_err() {
                syslog::reason("boot_restore_pending", "restore not confirmed");
            }
            return Err("automatic load declined");
        }
    }
    let mut ports = standalone::InputsCheck::default();
    let mut wait_for_stop = lease.waiter();
    let panel = app::badge::Panel::start().ok();
    let mut pass = || {
        // Even a long recovery must observe a stop or power transition.
        match lease.request() {
            Err(_) => {
                ports.invalidate();
                syslog::reason("poll_failed", "receipt unavailable");
                return Step::Pending;
            }
            Ok(Request::Disable | Request::Stop) => {
                ports.invalidate();
                return match release(&mut slot, stop_mode()) {
                    Ok(()) => Step::Stopped,
                    Err(e) => {
                        syslog::reason("release_wait", e);
                        Step::Pending
                    }
                };
            }
            Ok(Request::Run) => (),
        }
        if active().is_err() {
            ports.invalidate();
            return Step::Pending;
        }
        let result = scan(
            standalone::read_inputs,
            || ensure(&mut slot, &allowed),
            |images, id, loaded| {
                if loaded {
                    ports.invalidate();
                }
                if let Some(p) = &panel {
                    p.sample(id);
                }
                ports.repair(images, id, &allowed, || {
                    dsp_ok()?;
                    check(healthy(id)? && allowed(), "driver verification pending")
                })
            },
        );
        match result {
            Ok(step) => step,
            Err(e) => {
                ports.invalidate();
                syslog::reason("poll_failed", e);
                Step::Pending
            }
        }
    };
    loop {
        let mut start = Instant::now();
        if cycle(&mut pass, |delay| {
            wait_for_stop(delay);
            start = Instant::now();
        }) == Step::Stopped
        {
            return Ok(());
        }
        // Schedule from the last verified pass, never from the original fault.
        wait_for_stop(PERIOD.saturating_sub(start.elapsed()));
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hooks_are_checked_independently_of_activity() {
        let mut c: crate::Stats = HEALTH.iter().map(|(k, n)| (k.to_string(), *n)).collect();
        c.insert("calls_matched".into(), 999);
        assert!(ready(&c));
        for (k, n) in HEALTH {
            c.remove(k);
            assert!(!ready(&c));
            c.insert(k.into(), n + 1);
            assert!(!ready(&c));
            c.insert(k.into(), n);
        }
    }
    #[test]
    fn recovery_only_replaces_confirmed_owned_failure() {
        assert_eq!(decide(0, Some(1), || panic!()), Ok(Action::Load));
        assert_eq!(decide(1, Some(1), || Ok(true)), Ok(Action::Keep));
        assert_eq!(decide(1, Some(1), || Ok(false)), Ok(Action::Replace));
        assert!(decide(2, Some(1), || panic!()).is_err());
        assert!(decide(2, None, || panic!()).is_err());
        assert!(decide(2, Some(2), || Err("unreadable")).is_err());
    }
    #[test]
    fn scan_always_reads_all_inputs_then_one_driver_and_reconciles_in_same_pass() {
        let mut reads = [0; 4];
        let mut drivers = 0;
        let mut writes = 0;
        for n in 0..30 {
            let r = scan(
                || {
                    for i in &mut reads {
                        *i += 1;
                    }
                    reads
                },
                || {
                    drivers += 1;
                    if n == 2 {
                        Err("offline")
                    } else {
                        Ok(Driver::Ready(13))
                    }
                },
                |images, id, loaded| {
                    assert!(!loaded);
                    assert_eq!(id, 13);
                    assert_eq!(*images, [n + 1; 4]);
                    writes += 1;
                    Ok(true)
                },
            );
            assert_eq!(r.is_err(), n == 2);
        }
        assert_eq!((reads, drivers, writes), ([30; 4], 30, 29));
        assert_eq!(PERIOD.as_millis(), 2000);
    }

    #[test]
    fn just_loaded_never_uses_preload_edids() {
        let mut read = 0;
        assert_eq!(
            scan(
                || {
                    read += 1;
                    [read; 4]
                },
                || Ok(Driver::Loaded(9)),
                |images, id, reloaded| {
                    assert!(reloaded);
                    assert_eq!(id, 9);
                    assert_eq!(*images, [2; 4]);
                    Ok(false)
                }
            ),
            Ok(Step::Pending)
        );
    }
    #[test]
    fn slow_recovery_cannot_return_to_polling_on_a_timer() {
        for last in [Step::Verified, Step::Stopped] {
            let mut retries = 0;
            let mut steps = (0..40).map(|_| Step::Pending).chain([last]);
            let result = cycle(
                || steps.next().unwrap(),
                |delay| {
                    assert_eq!(delay, PERIOD);
                    retries += 1;
                },
            );
            assert_eq!(retries, 40);
            assert_eq!(result, last);
            assert!(steps.next().is_none());
        }
        assert_eq!(
            cycle(|| Step::Verified, |_| panic!("extra clean wait")),
            Step::Verified
        );
    }
}
