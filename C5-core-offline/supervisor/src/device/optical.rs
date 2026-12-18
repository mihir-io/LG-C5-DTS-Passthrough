//! Bounded measurement on the optical transmitter. The HDMI return channel
//! remains physically connected and must be quiet before sampling S/PDIF.
use super::*;
mod dark;

pub(super) const OPTICAL: [&str; 5] = [
    "external_optical",
    "passThrough",
    "on",
    "bitstream",
    "bitstream",
];

pub(super) fn history() -> Result<String> {
    let r = luna(
        "menu",
        json!({"category":"sound","keys":["prevSoundOutput"]}),
    )?;
    r["settings"]["prevSoundOutput"]
        .as_str()
        .filter(|s| {
            matches!(
                *s,
                "tv_speaker" | "external_arc" | "external_optical" | "tv_external_speaker"
            )
        })
        .map(str::to_owned)
        .ok_or("unknown previous output")
}
pub(super) fn select(outbound: bool) -> Result<()> {
    let (from, to) = if outbound {
        (ORDINARY, OPTICAL)
    } else {
        (OPTICAL, ORDINARY)
    };
    check(menu()? == from, "sound output changed")?;
    luna(
        "setting",
        json!({"category":"sound","settings":{"soundOutput":to[0]}}),
    )?;
    Ok(())
}
fn restore(previous: &str) -> Result<()> {
    // Even if a selector read or release fails, return to the receiver.
    // LG regenerates the profiles there. Final state is checked separately.
    let release = optical_profile::withdraw();
    // Restore the measured selectors and the original lab menu and input.
    for _ in 0..5 {
        if let Ok(m) = menu() {
            if m == ORDINARY {
                break;
            }
            check(m == OPTICAL, "unowned optical settings")?;
            let _ = select(false);
        }
        sleep(550)
    }
    check(menu()? == ORDINARY, "optical return refused")?;
    profile::home()?;
    sleep(950);
    let seen = history()?;
    if seen != previous {
        check(
            matches!(seen.as_str(), "external_arc" | "external_optical") && menu()? == ORDINARY,
            "foreign output history",
        )?;
        luna(
            "setting",
            json!({"category":"sound","settings":{"prevSoundOutput":previous}}),
        )?;
        sleep(400);
    }
    release?;
    check(
        history()? == previous && menu()? == ORDINARY,
        "optical history readback",
    )
}

pub(super) fn watchdog() -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    check(base.enhanced, "optical return route")?;
    let previous = guard::sound_history()?;
    let rx = guard::receive(std::io::stdin())?;
    guard::armed(&rx)?;
    let start = now();
    let _ = guard::await_release(&rx, start, start + 48_000_000, 10_000_000);
    restore(&previous)?;
    profile::finish(&base)?;
    guard::say("restored")
}

pub(super) fn isolated(f: &Frame) -> bool {
    f.outputs.1[..4] == ["1", "1", "1", "0"]
        && f.outputs.2[..3] == ["0", "0", "1"]
        && f.outputs.3[0] == "Off"
        && f.arc_on == "0"
}
pub(super) fn read_counter(f: &Frame) -> Result<u64> {
    f.optic_fields["underflow"]
        .as_str()
        .and_then(|s| s.parse().ok())
        .ok_or("optical underflow counter")
}
// Only a fresh callback for the optical endpoint can establish the control.
fn callback(lines: &[String], start: u64, end: u64, label: &str) -> Result<u64> {
    check(
        start < end && lines.len() <= 1024 && matches!(label, "pcm" | "ac3"),
        "optical callback scope",
    )?;
    let mut matched = None;
    for line in lines {
        let Some(at) = crate::output::stamp(line) else {
            continue;
        };
        if at <= start || at > end {
            continue;
        }
        if line.contains("hd status codec=") && line.ends_with(": accepted") {
            return Err("ARC acceptance during optical control");
        }
        if line.contains("_cb_output_status") {
            let words: Vec<_> = line.trim_end_matches('.').split_whitespace().collect();
            matched = (words.len() >= 9
                && words[words.len() - 8..words.len() - 4] == ["OPTIC", label, "2", "ch"]
                && words[words.len() - 4].parse::<u32>().is_ok()
                && words[words.len() - 3..] == ["acmod", "48000", "Hz"])
            .then_some(at)
        }
    }
    matched.ok_or("no current optical callback")
}
const REDUCED3: &str = "08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415";
pub(super) fn input_owner(f: &Frame, port: usize, codec: &str) -> bool {
    let Ok(p) = driver_index(port) else {
        return false;
    };
    let key = format!("HDMI_PORT{p}");
    let mut active = f.decoders.iter().filter(|row| row[1] == "1");
    active.next().is_some_and(|d| {
        d[0] == key
            && d[2] == "0"
            && d[5] == "1"
            && (d[3] == codec || codec == "DTS" && d[3] == "UNKNOWN")
    }) && active.next().is_none()
        && f.hdmi[2..4] == [codec, "48000"]
        && f.clocked()
}
pub(super) fn wait_optical(g: &mut guard::Guard) -> Result<()> {
    let t = now();
    loop {
        check(now() - t < 11_000_000, "optical input negotiation")?;
        g.send("tick")?;
        let f = Frame::read(1)?;
        check(
            f.owner == 0 && foreground()? == "1",
            "stock optical context",
        )?;
        if menu()? == OPTICAL && isolated(&f) && input_owner(&f, 1, "PCM") {
            return Ok(());
        }
        sleep(260)
    }
}
fn ac3_trial(g: &mut guard::Guard) -> Result<()> {
    let rx = guard::receive(std::io::stdin())?;
    select(true)?;
    wait_optical(g)?;
    g.send("tick")?;
    profile::launch(3)?;
    sleep(2700);
    let target = edid(3)?;
    report(
        &json!({"target":target,"ports":ports()?,"controls":controls()?,"frame":Frame::read(3)?}),
    )?;
    check(
        target == REDUCED3
            && menu()? == OPTICAL
            && foreground()? == "3"
            && absent()?
            && model()? == "TrueHD"
            && database()? == [DB, FACTORY]
            && pins()? == [1, 1],
        "unexpected optical source profile",
    )?;
    g.send("tick")?;
    let start = now();
    report(&json!({"request":"source","codec":"AC3","target":target}))?;
    check(
        rx.recv_timeout(Duration::from_secs(7)).as_deref() == Ok("AC3"),
        "no optical Dolby source",
    )?;
    let mut last = now();
    let mut stable = None;
    let mut sampled = 0;
    let mut proved = false;
    while now() - start < 20_000_000 {
        while let Ok(msg) = rx.try_recv() {
            check(msg == "tick", "source changed")?;
            last = now();
        }
        check(now() - last < 2_200_000, "lost source")?;
        let f = Frame::read(3)?;
        check(
            f.owner == 0 && f.edid == target && isolated(&f),
            "optical isolation lost",
        )?;
        if sampled % 4 == 0 {
            check(menu()? == OPTICAL && foreground()? == "3", "left Optical")?;
            report(&json!({"elapsed":now()-start,"frame":f}))?;
            g.send("tick")?;
        }
        sampled += 1;
        if input_owner(&f, 3, "AC3") && f.outputs.1[4] == "Pass-Through" {
            let (since, count) = *stable.get_or_insert((f.end, read_counter(&f)?));
            check(count == read_counter(&f)?, "AC3 optical underflow")?;
            if f.end - since >= 8_000_000 {
                proved = true;
                break;
            }
        } else {
            stable = None
        }
        sleep(180)
    }
    let events = driver::log(start)?;
    report(&json!({"events":events,"ac3_input":proved,"frame":Frame::read(3)?}))?;
    report(&json!({"request":"stop"}))?;
    loop {
        let msg = rx
            .recv_timeout(Duration::from_secs(4))
            .map_err(|_| "source stop")?;
        if msg == "stopped" {
            break;
        }
        check(msg == "tick" && now() - start < 24_000_000, "stop failed")?;
    }
    callback(&events, start, now(), "ac3")?;
    check(proved, "no sustained optical Dolby format")
}

fn control_window(g: &mut guard::Guard) -> Result<()> {
    let at = now();
    select(true)?;
    let mut stable = None;
    let mut n = 0;
    loop {
        let f = Frame::read(1)?;
        let m = menu()?;
        check(m == OPTICAL || m == ORDINARY, "unexpected output selection")?;
        check(
            f.owner == 0 && foreground()? == "1",
            "optical control context",
        )?;
        if n % 5 == 0 {
            report(&json!({"elapsed":now()-at,"output":m[0],"frame":f}))?;
            g.send("tick")?;
        }
        n += 1;
        let count = read_counter(&f)?;
        if m == OPTICAL && isolated(&f) && f.clocked() && f.hdmi[2..4] == ["PCM", "48000"] {
            let (since, old) = *stable.get_or_insert((f.end, count));
            check(count == old, "optical control underrun")?;
            if f.end - since > 4_000_000 {
                break;
            }
        } else {
            stable = None;
        }
        if now() - at > 12_000_000 {
            break;
        }
        sleep(220)
    }
    let events = driver::log(at)?;
    report(
        &json!({"ports":ports()?,"controls":controls()?,"history":history()?,"state":luna("state",json!({}))?["arcActivation"],"menu":menu()?,"events":events}),
    )?;
    callback(&events, at, now(), "pcm")?;
    check(
        stable.is_some_and(|(s, _)| now() - s >= 4_000_000),
        "optical PCM did not settle",
    )
}
pub(super) fn control(dolby: bool) -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    check(base.enhanced, "expected eARC baseline")?;
    stable_pcm(true, 0)?;
    let previous = guard::sound_history()?;
    let mut g = guard::armed_guard("--c5-optical-guard")?;
    let outcome = if dolby {
        ac3_trial(&mut g)
    } else {
        control_window(&mut g)
    };
    let done = g.finish("restored");
    let after = Snapshot::read()?;
    report(
        &json!({"stock":base==after,"guard":done.is_ok(),"result":outcome.err(),"previous":previous,"history":history()?}),
    )?;
    done?;
    check(
        after == base && history()? == previous,
        "optical control rollback",
    )?;
    stable_pcm(true, 0)?;
    outcome
}

// Check the event number as well as the stock field printed as ???.
pub(super) fn verify_core(
    lines: &[String],
    window: (u64, u64),
    slot: usize,
    count: u64,
) -> Result<u64> {
    let (at, end) = window;
    check(
        at < end && slot <= 1 && (1..=2).contains(&count) && lines.len() <= 1024,
        "optical output scope",
    )?;
    let mut last = None;
    let mut status = None;
    let mut hits = 0;
    for line in lines {
        let Some(t) = crate::output::stamp(line) else {
            continue;
        };
        if t <= at || t > end {
            continue;
        }
        if line.contains("hd status codec=") && line.ends_with(": accepted") {
            check(
                line.contains(&format!("codec=5 output-type=2 matched={slot} "))
                    && line.contains(&format!("adec{slot}-codec=48 started=1"))
                    && line.ends_with(&format!("decoder={slot}: accepted")),
                "optical status mismatch",
            )?;
            hits += 1;
            last = Some(t);
            status = None;
        }
        if line.contains("_cb_output_status") {
            let tail: Vec<_> = line
                .trim_end_matches('.')
                .split_whitespace()
                .rev()
                .take(8)
                .collect();
            status = (tail.len() == 8
                && tail[..3] == ["Hz", "48000", "acmod"]
                && tail[3].parse::<u32>().is_ok()
                && tail[4..] == ["ch", "2", "???", "OPTIC"])
            .then_some(t);
        }
    }
    check(hits == count, "optical acceptance count")?;
    let t = status.ok_or("no optical DTS callback")?;
    check(
        t.checked_sub(last.ok_or("no optical acceptance")?)
            .is_some_and(|dt| dt < 100_000),
        "optical callback timing",
    )?;
    Ok(t)
}

const TRIAL3: &str = optical_profile::TARGET[1];
// One input selection and two HDMI renegotiations can start a decoder
// before the first frame. A stale DTS name and a decoder match can survive
// a hotplug. Neither counts as evidence for the new source.
fn quiet_starts(f: &Frame, c: &crate::Stats) -> Result<u64> {
    let idle = *c.get("input_starts").ok_or("missing starts")?;
    let quiet = f.hdmi == ["1", "0", "NO_AUDIO", "0", "0", "0"]
        && f.decoders.iter().all(|d| d[1..3] == ["0", "1"]);
    let source = format!("HDMI_PORT{}", driver_index(3)?);
    let stale_muted = f.hdmi[2] == "DTS"
        && f.outputs.1[4] == "PCM"
        && f.decoders.iter().all(|d| d[2] == "1")
        && f.decoders
            .iter()
            .any(|d| d[1] == "1" && matches!(d[3].as_str(), "UNKNOWN" | "DTS"));
    let latched = f.hdmi[0] == "1"
        && f.hdmi[3..] == ["0", "0", "0"]
        && matches!(
            f.hdmi[2].as_str(),
            "DTS" | "PCM" | "NO_AUDIO" | "DEFAULT" | "UNKNOWN"
        )
        && f.decoders
            .iter()
            .filter(|d| d[1] == "1")
            .all(|d| d[0] == source && d[5] == "1")
        && f.decoders.iter().filter(|d| d[1] == "1").count() <= 1;
    check(
        idle <= 4
            && f.edid == TRIAL3
            && f.decoders.len() == 2
            && isolated(f)
            && (quiet
                || (latched
                    && idle > 0
                    && (stale_muted || c.get("calls_matched").is_some_and(|v| *v > 0))))
            && matches!(f.outputs.1[4].as_str(), "PCM" | "Pass-Through")
            && c.get("hd_status_accepts") == Some(&0)
            && [
                "calls_matched",
                "input_properties",
                "mute_fixes",
                "overrides",
            ]
            .iter()
            .all(|&k| c.get(k).is_some_and(|v| *v <= idle * 4)),
        "optical input not idle",
    )?;
    Ok(idle)
}

fn valid_starts(idle: u64, prior: u64, total: u64, locked: bool) -> bool {
    idle <= 4 && idle <= prior && prior <= total && total <= idle + 2 && (!locked || total == prior)
}

struct Trial<'a> {
    id: u64,
    profile: &'a mut guard::Guard,
    driver: &'a mut guard::Guard,
    sound: &'a mut guard::Guard,
    last: crate::Stats,
    idle_starts: Option<u64>,
    idle_matches: u64,
}
impl Trial<'_> {
    fn check_active(&mut self) -> Result<()> {
        check(
            owner()? == self.id && self.id != 0,
            "optical driver identity",
        )?;
        let c = counters()?;
        live::scoped(&self.last, &c, false)?;
        let starts = c["input_starts"];
        if self.last.get("input_starts") != Some(&starts) {
            report(
                &json!({"optical_starts":starts,"baseline":self.idle_starts,"accepts":c["hd_status_accepts"],"matches":c["calls_matched"]}),
            )?;
        }
        check(
            self.idle_starts.map_or_else(
                || starts <= 4 && c["hd_status_accepts"] == 0,
                |idle| {
                    valid_starts(
                        idle,
                        self.last.get("input_starts").copied().unwrap_or(0),
                        c["input_starts"],
                        self.last.get("hd_status_accepts").is_some_and(|v| *v != 0),
                    )
                },
            ) && c["calls_matched"] <= self.idle_matches + 8
                && c["mute_fixes"] <= 10
                && c["hd_status_accepts"] <= 2
                && c["hd_status_seen"] <= 9,
            "unexpected status during optical observation",
        )?;
        self.last = c;
        Ok(())
    }
    fn beat(&mut self) -> Result<()> {
        self.check_active()?;
        self.driver.send("tick")?;
        self.profile.send("tick")?;
        self.sound.send("tick")
    }
}

pub(super) fn route_guard() -> Result<()> {
    system()?;
    let previous = guard::sound_history()?;
    check(
        matches!(foreground()?.as_str(), "1" | "3")
            && menu()? == ORDINARY
            && receiver()?.0
            && model()? == profile::TRIAL
            && database()? == [DB, profile::CHANGED]
            && owner()? > 0
            && pins()? == [1, 1],
        "active optical guard context",
    )?;
    let rx = guard::receive(std::io::stdin())?;
    guard::armed(&rx)?;
    let start = now();
    let _ = guard::await_release(&rx, start, start + 94_000_000, 9_500_000);
    restore(&previous)?;
    guard::say("restored")
}

fn acquiring(codec: &str, rate: &str, age: u64, started: bool) -> bool {
    !started
        && age < 2_500_000
        && matches!(rate, "0" | "48000")
        && matches!(codec, "NO_AUDIO" | "UNKNOWN" | "DEFAULT" | "PCM")
}
fn dts_window(t: &mut Trial<'_>, base: &Snapshot) -> Result<()> {
    let rx = guard::receive(std::io::stdin())?;
    t.beat()?;
    select(true)?;
    let start = now();
    loop {
        t.beat()?;
        let f = Frame::read(1)?;
        check(
            f.owner == t.id && foreground()? == "1" && now() - start < 10_000_000,
            "optical start timeout",
        )?;
        if menu()? == OPTICAL && isolated(&f) && input_owner(&f, 1, "PCM") {
            break;
        }
        sleep(180);
    }
    t.beat()?;
    profile::launch(3)?;
    sleep(2200);
    optical_profile::constrain(base, t.id, || t.beat())?;
    let switch = now();
    let mut seen = None;
    loop {
        t.beat()?;
        let f = Frame::read(3)?;
        check(
            f.owner == t.id && menu()? == OPTICAL && foreground()? == "3",
            "optical probe scope",
        )?;
        if f.edid == TRIAL3 && !f.clocked() && isolated(&f) && pins()? == [1, 1] {
            if f.end - *seen.get_or_insert(f.end) >= 850_000 {
                break;
            }
        } else {
            seen = None
        }
        if now() - switch > 7_000_000 {
            report(&json!({"frame":f,"ports":ports()?,"controls":controls()?,"stats":t.last}))?;
            return Err("no quiet generated optical profile");
        }
        sleep(180)
    }
    check(
        model()? == profile::TRIAL && database()? == [DB, profile::CHANGED],
        "model changed",
    )?;
    t.beat()?;
    let before = t.last["input_starts"];
    let quiet = Frame::read(3)?;
    t.beat()?;
    report(&json!({"frame":quiet,"controls":controls()?,"ports":ports()?,"stats":t.last}))?;
    check(
        quiet.owner == t.id && before == t.last["input_starts"],
        "optical start during idle check",
    )?;
    t.idle_starts = Some(quiet_starts(&quiet, &t.last)?);
    t.idle_matches = t.last["calls_matched"];
    let at = now();
    report(&json!({"request":"source","codec":"DTS","target":TRIAL3}))?;
    check(
        rx.recv_timeout(Duration::from_secs(6)).as_deref() == Ok("DTS"),
        "no core-only source",
    )?;
    let mut last = now();
    let source_ready = last;
    let mut active = None;
    let mut proof = None;
    let mut ready = None;
    let mut n = 0;
    let observed = (|| {
        // Allow one full 16 s test clip. The source, sound selection and
        // driver retain their own independent, nonrenewable hard limits.
        while now() - at < 23_000_000 {
            while let Ok(msg) = rx.try_recv() {
                check(msg == "tick", "source lost")?;
                last = now()
            }
            check(now() - last < 1_800_000, "optical source timed out")?;
            let f = Frame::read(3)?;
            let starting = active.is_none()
                && acquiring(
                    &f.hdmi[2],
                    &f.hdmi[3],
                    f.end - source_ready,
                    f.decoders.iter().any(|d| d[1] == "1"),
                );
            let carrier = !f.clocked() || (f.hdmi[2] == "DTS" && f.hdmi[3] == "48000") || starting;
            if !carrier || n % 5 == 0 || (starting && f.clocked()) {
                report(&json!({"elapsed":now()-at,"frame":f,"stats":counters()?}))?;
            }
            check(
                f.owner == t.id && f.edid == TRIAL3 && isolated(&f),
                "unexpected optical route",
            )?;
            check(carrier, "unexpected HDMI carrier")?;
            t.check_active()?;
            if n % 5 == 0 {
                check(
                    foreground()? == "3" && menu()? == OPTICAL && pins()? == [1, 1],
                    "output changed",
                )?;
                t.beat()?;
            }
            n += 1;
            let accepts = t.last["hd_status_accepts"];
            if input_owner(&f, 3, "DTS")
                && f.outputs.1[4] == "Pass-Through"
                && accepts > 0
                && t.last["calls_matched"] > t.idle_matches
            {
                let slot = f
                    .decoders
                    .iter()
                    .position(|d| d[1] == "1")
                    .ok_or("decoder slot")?;
                let (since, underflow, old, prior) =
                    *active.get_or_insert((f.end, read_counter(&f)?, slot, accepts));
                if prior != accepts || old != slot || read_counter(&f)? != underflow {
                    check(
                        ready.is_none() && f.end - since < 1_000_000,
                        "unstable optical stream",
                    )?;
                    active = None;
                } else if ready.is_none() && f.end - since > 250_000 {
                    let cb = verify_core(&driver::log(at)?, (at, f.end), slot, accepts)?;
                    report(&json!({"optical_ready":cb,"slot":slot,"count":accepts}))?;
                    ready = Some(cb);
                } else if f.end - since > 16_000_000 {
                    let cb = verify_core(&driver::log(at)?, (at, f.end), slot, accepts)?;
                    check(ready == Some(cb), "optical callback changed")?;
                    report(
                        &json!({"optical_callback":cb,"slot":slot,"count":accepts,"steady_us":f.end-since,"frame":f}),
                    )?;
                    proof = Some(cb);
                    return Ok(());
                }
            } else {
                check(ready.is_none(), "lost optical DTS after confirmation")?;
                active = None
            }
            sleep(80)
        }
        Err("no verified optical core output")
    })();
    report(&json!({"request":"stop"}))?;
    let log = driver::log(at)?;
    let events: Vec<_> = log
        .iter()
        .filter(|s| {
            s.contains("_cb_output_status")
                || s.contains("hd status codec=")
                || s.contains("eARC Output Format")
        })
        .collect();
    report(&json!({"events":events,"verified_callback":proof,"stats":counters()?}))?;
    let stop = now();
    loop {
        check(now() - stop < 3_000_000, "source did not release")?;
        let msg = rx
            .recv_timeout(Duration::from_secs(3))
            .map_err(|_| "missing source closure")?;
        if msg == "stopped" {
            break;
        }
        check(msg == "tick", "source close failed")?;
    }
    observed
}

pub(super) fn probe(measure_hd: Option<bool>) -> Result<()> {
    check(Snapshot::read()?.enhanced, "requires measured OREI return")?;
    session(|base, id, _, mg, dg| {
        check(base.enhanced, "unexpected baseline")?;
        let previous = guard::sound_history()?;
        let mut g = guard::armed_guard("--c5-optical-route-guard")?;
        let mut trial = Trial {
            id,
            driver: dg,
            profile: mg,
            sound: &mut g,
            last: crate::Stats::new(),
            idle_starts: None,
            idle_matches: 0,
        };
        let result = match measure_hd {
            None => dts_window(&mut trial, base),
            Some(hd) => dark::measure(&mut trial, base, hd),
        };
        // A source whose host disappeared expires independently in five seconds.
        if result.is_err() {
            sleep(5350)
        }
        dg.send("tick")?;
        mg.send("tick")?;
        g.finish("restored")?;
        if measure_hd.is_some() {
            dark::off_at_rest(id)?;
        }
        check(history()? == previous, "optical history")?;
        dg.send("tick")?;
        mg.send("tick")?;
        result
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    fn dolby_frame() -> Frame {
        Frame {
            begin: 40_000,
            end: 40_800,
            owner: 0,
            hdmi: ["1", "1", "AC3", "48000", "5184", "468750"].map(str::to_owned),
            decoders: vec![
                ["HDMI_PORT1", "1", "0", "AC3", "6", "1"].map(str::to_owned),
                ["HDMI_PORT3", "0", "1", "PCM", "2", "1"].map(str::to_owned),
            ],
            outputs: (
                40_500,
                ["1", "1", "1", "0", "Pass-Through", "2", "0", "0"].map(str::to_owned),
                ["0", "0", "1", "PCM", "2", "0"].map(str::to_owned),
                ["Off", "2", "0"].map(str::to_owned),
            ),
            arc_on: "0".into(),
            arc_fields: json!({"Underflow":"0"}),
            optic_fields: json!({"mode":"NONE","underflow":"43","mix":"0"}),
            edid: REDUCED3.into(),
            input1: "unrelated".into(),
        }
    }
    #[test]
    fn idle_input_start_is_separate_and_cannot_renew() {
        let mut f = dolby_frame();
        f.hdmi = ["1", "0", "NO_AUDIO", "0", "0", "0"].map(str::to_owned);
        f.edid = TRIAL3.into();
        f.decoders[0][1] = "0".into();
        f.decoders[0][2] = "1".into();
        f.outputs.1[4] = "PCM".into();
        let mut c = crate::Stats::new();
        for k in [
            "calls_matched",
            "hd_status_accepts",
            "input_properties",
            "mute_fixes",
            "overrides",
            "input_starts",
        ] {
            c.insert(k.into(), 0);
        }
        assert_eq!(quiet_starts(&f, &c), Ok(0));
        c.insert("input_starts".into(), 1);
        assert_eq!(quiet_starts(&f, &c), Ok(1));
        for key in c.keys() {
            let mut other = c.clone();
            *other.get_mut(key).unwrap() += 5;
            assert!(quiet_starts(&f, &other).is_err());
        }
        let mut running = f.clone();
        running.decoders[0][1] = "1".into();
        assert!(quiet_starts(&running, &c).is_err());
        let mut stale = c.clone();
        stale.insert("calls_matched".into(), 2);
        running.hdmi = ["1", "1", "DTS", "0", "0", "0"].map(str::to_owned);
        running.decoders[0][3] = "UNKNOWN".into();
        assert_eq!(quiet_starts(&running, &c), Ok(1));
        running.decoders[0][2] = "0".into();
        assert!(quiet_starts(&running, &c).is_err());
        assert_eq!(quiet_starts(&running, &stale), Ok(1));
        stale.insert("hd_status_accepts".into(), 1);
        assert!(quiet_starts(&running, &stale).is_err());
        stale.insert("hd_status_accepts".into(), 0);
        running.hdmi[4] = "5184".into();
        assert!(quiet_starts(&running, &stale).is_err());
        f.hdmi[3] = "48000".into();
        assert!(quiet_starts(&f, &c).is_err());
        assert!(valid_starts(0, 1, 2, false));
        assert!(valid_starts(1, 2, 3, false));
        assert!(valid_starts(1, 3, 3, true));
        assert!(!valid_starts(1, 2, 3, true));
        assert!(!valid_starts(1, 3, 4, false));
        assert!(!valid_starts(0, 2, 3, false));
        assert!(valid_starts(3, 4, 5, false));
        assert!(!valid_starts(3, 5, 6, false));
        assert!(!valid_starts(5, 5, 6, false));
    }
    #[test]
    fn optical_and_arc_must_be_exclusive() {
        let f = dolby_frame();
        assert!(isolated(&f));
        assert_eq!(read_counter(&f), Ok(43));
        for i in 0..4 {
            let mut r = f.clone();
            r.outputs.1[i] = if i < 3 { "0" } else { "1" }.into();
            assert!(!isolated(&r));
        }
        for i in 0..3 {
            let mut r = f.clone();
            r.outputs.2[i] = if i < 2 { "1" } else { "0" }.into();
            assert!(!isolated(&r));
        }
        let mut r = f.clone();
        r.outputs.3[0] = "On".into();
        assert!(!isolated(&r));
        let mut r = f;
        r.arc_on = "1".into();
        assert!(!isolated(&r));
    }
    #[test]
    fn active_input_needs_clock_and_exact_decoder() {
        let mut f = dolby_frame();
        assert!(input_owner(&f, 3, "AC3"));
        assert!(!input_owner(&f, 1, "AC3"));
        assert!(!input_owner(&f, 3, "DTS"));
        f.hdmi[2] = "DTS".into();
        assert!(!input_owner(&f, 3, "DTS"));
        f.decoders[0][3] = "UNKNOWN".into();
        assert!(input_owner(&f, 3, "DTS"));
        for i in [0, 1, 3, 4, 5] {
            let mut r = f.clone();
            r.hdmi[i] = "0".into();
            assert!(!input_owner(&r, 3, "DTS"));
        }
        f.decoders[1][1] = "1".into();
        assert!(!input_owner(&f, 3, "DTS"));
    }
    #[test]
    fn dts_callback_cannot_cross_outputs_or_decoders() {
        let status="[ 17.110000] earc_route: hd status codec=5 output-type=2 matched=0 adec0-codec=48 started=1 adec1-codec=1 started=0 decoder=0: accepted".to_owned();
        let optic =
            "[ 17.110125] aud_output _cb_output_status 706: OPTIC ??? 2 ch 2 acmod 48000 Hz."
                .to_owned();
        let verify = |lines: &[String]| verify_core(lines, (17_000_000, 18_000_000), 0, 1);
        assert_eq!(verify(&[status.clone(), optic.clone()]), Ok(17_110_125));
        assert!(verify(std::slice::from_ref(&optic)).is_err());
        assert!(verify(&[optic.clone(), status.clone()]).is_err());
        assert!(verify(&[status.clone(), status.clone(), optic.clone()]).is_err());
        assert!(verify(&[status.clone(), optic.clone(), status.clone()]).is_err());
        let second = "[ 17.110000] earc_route: hd status codec=5 output-type=2 matched=1 adec0-codec=1 started=0 adec1-codec=48 started=1 decoder=1: accepted".to_owned();
        let lines = [second, optic.clone()];
        assert!(verify(&lines).is_err());
        let window = (17_000_000, 18_000_000);
        assert_eq!(verify_core(&lines, window, 1, 1), Ok(17_110_125));
        assert!(verify_core(&lines, window, 1, 2).is_err());
        assert!(verify_core(&lines, (17_110_000, window.1), 1, 1).is_err());
        assert!(verify_core(&lines, (window.0, 17_110_124), 1, 1).is_err());
        for (a, b) in [
            ("OPTIC", "ARC"),
            ("???", "pcm"),
            ("48000", "192000"),
            ("17.110", "17.610"),
        ] {
            assert!(verify(&[status.clone(), optic.replace(a, b)]).is_err());
        }
        for (a, b) in [
            ("output-type=2", "output-type=3"),
            ("codec=5", "codec=7"),
            ("matched=0", "matched=1"),
            ("started=1", "started=0"),
            ("accepted", "stock"),
        ] {
            assert!(verify(&[status.replace(a, b), optic.clone()]).is_err());
        }
        assert!(verify(&[status, optic.clone(), optic.replace("???", "pcm")]).is_err());
    }
    #[test]
    fn only_the_latest_optical_control_counts() {
        let cb = "[   45.010000] _cb_output_status : OPTIC ac3 2 ch 7 acmod 48000 Hz.".to_owned();
        let verify = |v: &[String]| callback(v, 45_000_000, 45_100_000, "ac3");
        assert_eq!(verify(std::slice::from_ref(&cb)), Ok(45_010_000));
        for (a, b) in [
            ("OPTIC", "ARC"),
            ("ac3", "pcm"),
            ("ac3", "???"),
            ("48000", "192000"),
            ("45.010", "45.000"),
            ("2 ch", "8 ch"),
            ("OPTIC", "OPTIC_LG"),
        ] {
            assert!(verify(&[cb.replace(a, b)]).is_err());
        }
        assert!(verify(&[cb.clone(), cb.replace("ac3", "pcm")]).is_err());
        assert!(verify(&[
            cb,
            "[ 45.020000] hd status codec=5 output-type=3: accepted".to_owned()
        ])
        .is_err());
    }
    #[test]
    fn optical_owns_one_output() {
        assert_eq!(ORDINARY[1..], OPTICAL[1..]);
        assert_eq!(OPTICAL[0], "external_optical");
        assert_ne!(ORDINARY[0], OPTICAL[0]);
    }
    #[test]
    fn pending_labels_require_idle_decoder() {
        assert!(acquiring("UNKNOWN", "48000", 510_000, false));
        assert!(!acquiring("UNKNOWN", "48000", 2_500_000, false));
        assert!(!acquiring("NO_AUDIO", "0", 300_000, true));
        assert!(!acquiring("DTS_HD", "192000", 100_000, false));
        assert!(!acquiring("PCM", "96000", 100_000, false));
        assert!(!acquiring("AC3", "48000", 100_000, false));
    }
}
