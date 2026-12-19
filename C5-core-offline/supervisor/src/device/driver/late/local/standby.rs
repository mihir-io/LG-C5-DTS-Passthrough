//! One bounded standby observation. Power control stays outside the TV worker.
//! Observe fresh audio after wake without sending any decoder or power command.
use super::*;
use crate::Stats;

pub(super) fn awake() -> u64 {
    let t = rustix::time::clock_gettime(rustix::time::ClockId::Monotonic);
    t.tv_sec as u64 * 1_000_000 + t.tv_nsec as u64 / 1000
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum State {
    Before,
    Down,
    After,
}
fn step(prev: State, p: &Value) -> Result<State> {
    match (p["state"].as_str(), p.get("processing")) {
        (Some("Active Standby" | "Suspend" | "Suspend To RAM"), _) if prev != State::After => {
            Ok(State::Down)
        }
        (Some("Active"), None) if prev == State::Down => Ok(State::After),
        (Some("Active"), _) => Ok(prev),
        (Some("Active Standby"), _) => Err("second standby"),
        _ => Err("unexpected power state"),
    }
}
fn power() -> Result<Value> {
    luna("power", json!({}))
}
fn bounded(old: &Stats, new: &Stats) -> Result<()> {
    for (k, limit) in [
        ("input_starts", 4),
        ("hd_status_accepts", 2),
        ("mute_fixes", 12),
        ("calls_matched", 16),
    ] {
        check(
            new[k].checked_sub(old[k]).is_some_and(|n| n <= limit),
            "standby activity limit",
        )?;
    }
    Ok(())
}
fn locked(f: &Frame, s: &Snapshot, p: &Proof, id: u64) -> Option<usize> {
    let slot = slot_for(f, s, p.port, id, p.sig)?;
    (f.decoders[slot][1..3] == ["1", "0"] && f.outputs.2[3] == "Pass-Through").then_some(slot)
}

pub(super) fn monitor(
    s: &Snapshot,
    p: &Proof,
    id: u64,
    profile: &mut Guard,
    driver: &mut Guard,
) -> Result<()> {
    let port = p.port;
    let suspend = number("/sys/power/suspend_stats/success")?;
    let fail = number("/sys/power/suspend_stats/fail")?;
    let initial = power()?;
    let settings = luna(
        "menu",
        json!({"category":"option","keys":["quickStartMode"]}),
    )?;
    let quick = &settings["settings"]["quickStartMode"];
    check(
        matches!(quick.as_str(), Some("off" | "on")),
        "quick start state",
    )?;
    check(
        initial["state"] == "Active" && initial.get("processing").is_none(),
        "power preimage",
    )?;
    let origin = counters()?;
    let mut last = origin.clone();
    let start = now();
    let mut seen = State::Before;
    let mut wake = None;
    let mut edge = 0;
    let mut first = None;
    let mut poll = 0;
    let mut sample = 0;
    let mut prior = None;
    let mut next = 0;
    let mut link: Option<Link> = None;
    let mut last_issue = "no verified wake";
    report(
        &json!({"standby_ready":p.sig.name,"port":port,"at":start,"suspend":suspend,"owner":id,"pid":std::process::id(),"before":origin,"quick_start":quick}),
    )?;
    while now() - start < 198_000_000 {
        check(owner()? == id, "driver changed in standby")?;
        let c = counters()?;
        crate::device::live::scoped(&last, &c, true)?;
        bounded(&origin, &c)?;
        last = c;
        if now() >= poll {
            let state = power()?;
            let cur = step(seen, &state)?;
            if cur != seen {
                let at = now();
                if cur == State::Down {
                    edge = awake();
                    first = None;
                }
                if cur == State::After {
                    wake = Some(at);
                }
                report(
                    &json!({"power":state,"at":at,"awake":awake(),"owner":id,"suspends":number("/sys/power/suspend_stats/success")?,"counts":last}),
                )?;
                seen = cur;
            }
            poll = now() + 305_000;
        }
        if now() >= next {
            driver.send("tick")?;
            profile.send("tick")?;
            next = now() + 465_000;
        }
        if seen == State::Before {
            check(now() - start < 48_000_000, "no standby request")?;
        }
        if let Some(woke) = wake {
            check(now() - woke < 58_000_000, last_issue)?;
            let f = Frame::read(port)?;
            let status = (
                f.hdmi[2].clone(),
                f.outputs.2.clone(),
                f.edid.clone(),
                f.input1.clone(),
                f.decoders.clone(),
            );
            if prior.as_ref() != Some(&status) || now() >= sample {
                report(
                    &json!({"wake_frame":f.hdmi,"at":now(),"port":port,"decoders":f.decoders,"out":f.outputs.2,"earc":f.outputs.3,"ports":ports()?,"front":foreground()?,"counts":last}),
                )?;
                prior = Some(status);
                sample = now() + 6_000_000;
            }
            if let Some(slot) = locked(&f, s, p, id) {
                let key = (
                    slot,
                    last["input_starts"],
                    last["hd_status_accepts"],
                    f.underflow()?,
                );
                let (old, since) = *first.get_or_insert((key, now()));
                if old != key {
                    first = None;
                    link = None;
                } else if now() - since >= 2_600_000 {
                    let a = link.take().ok_or("no new transport")?;
                    let b = Link::read(port)?;
                    check(
                        a.generation == b.generation && b.audio > a.audio && b.video > a.video,
                        "transport stalled on wake",
                    )?;
                    check(
                        number("/sys/power/suspend_stats/fail")? == fail,
                        "suspend failed",
                    )?;
                    idle::health()?;
                    check(
                        info(slot, port)?[1..3] == [1, p.sig.code],
                        "decoder readback on wake",
                    )?;
                    session(s, port, id)?;
                    let cb = {
                        check(
                            key.2 > origin["hd_status_accepts"]
                                && key.1 > origin["input_starts"]
                                && last["calls_matched"] > origin["calls_matched"],
                            "missing new bypass",
                        )?;
                        crate::output::verify(&log(edge)?, edge, now(), p.sig.name, slot, true)?
                    };
                    let end = Frame::read(port)?;
                    check(
                        locked(&end, s, p, id) == Some(slot)
                            && end.underflow()? == key.3
                            && counters()? == last,
                        "unstable wake",
                    )?;
                    report(
                        &json!({"wake_verified":p.sig.name,"owner":id,"pid":std::process::id(),"port":port,"slot":slot,"at":now(),"first_us":since.saturating_sub(woke),"callback":cb,"underflow":key.3,"audio_info":b.audio-a.audio,"video_info":b.video-a.video,"counts":last,"suspend":number("/sys/power/suspend_stats/success")?}),
                    )?;
                    for i in 0..105 {
                        if i % 4 == 0 {
                            driver.send("tick")?;
                            profile.send("tick")?;
                        }
                        let end = Frame::read(port)?;
                        if matches!(end.hdmi[2].as_str(), "NO_AUDIO" | "PCM") {
                            return Ok(());
                        }
                        sleep(120);
                    }
                    return Err("source did not release after wake");
                } else if link.is_none() {
                    link = Some(Link::read(port)?);
                }
            } else {
                first = None;
                link = None;
                last_issue = "no matching eARC signal after wake";
            }
        }
        sleep(110);
    }
    Err("standby time limit")
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_credit_real_standby_then_active() {
        let active = json!({"state":"Active"});
        let down = json!({"state":"Active Standby"});
        assert_eq!(step(State::Before, &active), Ok(State::Before));
        assert!(step(State::Before, &json!({"state":"Screen Off"})).is_err());
        assert_eq!(step(State::Before, &down), Ok(State::Down));
        assert_eq!(
            step(
                State::Down,
                &json!({"state":"Active","processing":"Screen On"})
            ),
            Ok(State::Down)
        );
        assert_eq!(step(State::Down, &active), Ok(State::After));
        assert!(step(State::After, &down).is_err());
        assert!(step(State::Before, &json!({})).is_err());
    }
    #[test]
    fn guard_expires_by_running_time() {
        let (tx, rx) = std::sync::mpsc::channel();
        tx.send("tick".into()).unwrap();
        tx.send("release".into()).unwrap();
        let time = std::cell::Cell::new(0u64);
        let tick = || {
            time.set(time.get() + 1);
            time.get()
        };
        assert_eq!(guard::await_clock(&rx, 0, 900, 300, tick), "release");
        assert_eq!(guard::await_clock(&rx, 0, 2, 300, tick), "hard");
        assert_eq!(guard::await_clock(&rx, 0, 900, 1, tick), "expired");
    }
}
