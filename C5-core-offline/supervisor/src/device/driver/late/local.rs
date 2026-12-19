//! One audio retry with no workstation replies. The short lab wrapper
//! owns the temporary model/EDID. The retry itself changes neither.
use super::*;
mod continuity;
mod endurance;
mod evidence;
mod first;
mod standby;
pub(in crate::device) mod startup;
#[derive(Clone, Copy, PartialEq, Eq)]
pub(in crate::device) enum Trial {
    Short,
    First,
    Endurance,
    Standby,
}
impl Trial {
    fn wait(self, rx: &Receiver<String>, driver: bool) -> &'static str {
        let period = if driver { 21_000_000 } else { 68_000_000 };
        let limit = match (self, driver) {
            (Trial::First, true) => 85_000_000,
            (Trial::First, false) => 215_000_000,
            (Trial::Standby, true) => 240_000_000,
            (Trial::Standby, false) => 355_000_000,
            (Trial::Endurance, true) => endurance::DRIVER_LIMIT,
            (Trial::Endurance, false) => endurance::MODEL_LIMIT,
            (Trial::Short, true) => 49_000_000,
            (Trial::Short, false) => 161_000_000,
        };
        if self == Trial::Standby {
            let t = standby::awake();
            guard::await_clock(rx, t, t + limit, period, standby::awake)
        } else {
            let t = now();
            await_release(rx, t, t + limit, period)
        }
    }
}
use evidence::{classify, pid, rejection_time, session, slot_for, stopped, Link};

const FRESH: u64 = 14_000_000;

pub(super) struct Proof {
    pub(super) port: usize,
    slot: usize,
    sig: Signal,
    link: Link,
    after: u64,
    rejected: u64,
    request: Option<continuity::Request>,
    n: String,
    cts: u64,
}
fn selected(s: &Snapshot) -> Result<usize> {
    s.front
        .parse::<usize>()
        .ok()
        .filter(|p| (1..=4).contains(p))
        .ok_or("no active HDMI socket")
}
impl Proof {
    pub(super) fn event_driven(&self) -> bool {
        self.request.is_some()
    }

    fn detect(s: &Snapshot, after: u64) -> Result<Self> {
        let proof = Self::read(s, after, false)?;
        check(
            now()
                .checked_sub(proof.rejected)
                .is_some_and(|age| age < FRESH),
            "old decoder event",
        )?;
        Ok(proof)
    }
    // Only launcher startup may qualify a read against a previously
    // captured, still-live rejection. Other callers must use detect.
    fn read(s: &Snapshot, after: u64, use_events: bool) -> Result<Self> {
        let port = selected(s)?;
        let f = Frame::read(port)?;
        let sig = classify(&f).ok_or("no live DTS")?;
        let slot = slot_for(&f, s, port, 0, sig).ok_or("ambiguous binding")?;
        check(stopped(&f, slot), "already started or not muted")?;
        let lines = command("dmesg", &[], 2)?;
        let request = use_events
            .then(|| continuity::capture(&lines, after, &s.services, port, slot, sig.code))
            .transpose()?;
        let rejected = match request {
            Some(req) => req.failed,
            None => rejection_time(&lines, after, now(), pid(s)?, slot, sig.code)
                .ok_or("no fresh LG rejection")?,
        };
        let proof = Self {
            port,
            slot,
            sig,
            link: Link::read(port)?,
            after,
            rejected,
            request,
            n: f.hdmi[4].clone(),
            cts: f.hdmi[5].parse().map_err(|_| "clock")?,
        };
        proof.check_stopped(s)?;
        Ok(proof)
    }
    fn check_stopped(&self, s: &Snapshot) -> Result<()> {
        let f = Frame::read(self.port)?;
        check(
            self.binding(&f, s, 0) == Some(self.slot)
                && stopped(&f, self.slot)
                && info(self.slot, self.port)?[1..5] == [0, 0, 0, 0]
                && absent()?,
            "no rejected idle decoder",
        )
    }
    pub(super) fn binding(&self, f: &Frame, s: &Snapshot, id: u64) -> Option<usize> {
        let cts = f.hdmi[5].parse::<u64>().ok()?;
        if f.hdmi[4] != self.n || cts.abs_diff(self.cts) > self.cts / 100 {
            return None;
        }
        slot_for(f, s, self.port, id, self.sig)
    }
    pub(super) fn context(&self, s: &Snapshot, id: u64) -> Result<()> {
        session(s, self.port, id)?;
        check(
            self.binding(&Frame::read(self.port)?, s, id) == Some(self.slot),
            "signal moved",
        )
    }
    fn fresh(&self, s: &Snapshot) -> Result<()> {
        let d = command("dmesg", &[], 2)?;
        if self.request.is_some() {
            return self.same_request(&d, s);
        }
        check(
            rejection_time(&d, self.after, now(), pid(s)?, self.slot, self.sig.code)
                == Some(self.rejected),
            "LG decoder generation changed",
        )
    }
    fn same_request(&self, log: &str, s: &Snapshot) -> Result<()> {
        let current = continuity::capture(
            log,
            self.after,
            &s.services,
            self.port,
            self.slot,
            self.sig.code,
        )?;
        check(self.request == Some(current), "HDMI request changed")
    }
    fn sample_link(&self, s: &Snapshot, id: u64) -> Result<(u64, Link)> {
        let t = now();
        let a = Link::read(self.port)?;
        check(
            self.link.generation == a.generation
                && a.audio >= self.link.audio
                && a.video >= self.link.video
                && self.binding(&Frame::read(self.port)?, s, id) == Some(self.slot),
            "input generation changed",
        )?;
        Ok((t, a))
    }
    // Include time spent reading the route in the packet observation.
    // No writes or external authorization can occur inside this interval.
    // If the query was slow, gather an entirely fresh pair of samples.
    fn advancing(
        &self,
        s: &Snapshot,
        id: u64,
        inspect: impl FnOnce() -> Result<()>,
    ) -> Result<(Link, Link)> {
        let (mut t, mut a) = self.sample_link(s, id)?;
        let started = now();
        inspect()?;
        if now() - t > 420_000 {
            (t, a) = self.sample_link(s, id)?;
            sleep(122);
        } else {
            let remaining = 122_000u64.saturating_sub(now() - started);
            if remaining > 0 {
                sleep(remaining.div_ceil(1_000));
            }
        }
        let b = Link::read(self.port)?;
        check(
            a.advances(b, now() - t)
                && self.binding(&Frame::read(self.port)?, s, id) == Some(self.slot)
                && foreground()? == s.front,
            "HDMI counters stalled or signal changed",
        )?;
        Ok((a, b))
    }
    pub(super) fn progress(&self, s: &Snapshot, id: u64, phase: &str) -> Result<()> {
        self.confirm_during(s, id, phase, || Ok(()))
    }
    pub(super) fn confirm_during(
        &self,
        s: &Snapshot,
        id: u64,
        phase: &str,
        inspect: impl FnOnce() -> Result<()>,
    ) -> Result<()> {
        let (a, b) = self.advancing(s, id, inspect)?;
        self.fresh(s)?;
        self.report_progress(phase, a, b)
    }
    // Final observation only. No decoder or mixer request follows this check.
    pub(super) fn playback(&self, s: &Snapshot, id: u64) -> Result<()> {
        let (a, b) = self.advancing(s, id, || Ok(()))?;
        let log = command("dmesg", &[], 2)?;
        if self.request.is_some() {
            self.same_request(&log, s)?;
        } else {
            check(
                evidence::latest_pair(&log, self.after, now(), pid(s)?, self.slot, self.sig.code)
                    == Some(self.rejected),
                "LG decoder generation changed during playback",
            )?;
        }
        self.report_progress("complete", a, b)
    }
    fn report_progress(&self, phase: &str, a: Link, b: Link) -> Result<()> {
        report(
            &json!({"local_proof":phase,"at":now(),"audio_info":[a.audio,b.audio],
            "video_info":[a.video,b.video],"port":self.port,"slot":self.slot}),
        )
    }
    fn ticket(&self, s: &Snapshot) -> Result<String> {
        let mut bytes = serde_json::to_vec(&(
            s,
            self.port,
            self.slot,
            self.sig.code,
            self.rejected,
            &self.n,
            self.link.generation,
        ))
        .map_err(|_| "audio identity")?;
        if let Some(req) = self.request {
            serde_json::to_writer(&mut bytes, &req).map_err(|_| "request identity")?;
        }
        Ok(sha(&bytes))
    }
}

// A brief gap between LG's Stop and a new Start is not a safe time
// to unload. Require a full second of unchanged PCM or no audio.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Idle {
    Pcm(usize),
    Silent,
}
fn idle_state(f: &Frame, port: usize) -> Option<Idle> {
    if f.decoders.len() != 2 || !f.output(true) {
        return None;
    }
    if f.hdmi[2] == "NO_AUDIO" && f.decoders.iter().all(|d| d[1] == "0") {
        return Some(Idle::Silent);
    }
    if f.hdmi[2] != "PCM" || !f.clocked() {
        return None;
    }
    let name = format!("HDMI_PORT{}", driver_index(port).ok()?);
    let i = f
        .decoders
        .iter()
        .position(|d| d[0] == name && d[1..4] == ["1", "0", "PCM"] && d[5] == "1")?;
    (f.decoders[1 - i][1] == "0").then_some(Idle::Pcm(i))
}
fn stable_idle(port: usize, id: u64, trial: Trial) -> Result<bool> {
    let mut last = None;
    let mut since = now();
    // LG can open PCM and issue two more route callbacks after wake.
    // A quiet decoder alone did not exclude this last route operation.
    let wake = trial == Trial::Standby;
    let quiet = if wake { 2_100_000 } else { 1_100_000 };
    let read = || -> Result<_> {
        let f = Frame::read(port)?;
        check(f.owner == id, "release owner")?;
        let stats = if wake { Some(counters()?) } else { None };
        Ok(idle_state(&f, port).map(|s| (s, stats)))
    };
    for _ in 0..if wake { 52 } else { 32 } {
        let state = read()?;
        if state.is_none() || last != state {
            since = now();
        } else if now() - since >= quiet && foreground()? == port.to_string() {
            if read()? == state {
                return Ok(true);
            }
            since = now();
        }
        last = state;
        sleep(125);
    }
    Ok(false)
}
fn settle(port: usize, id: u64, trial: Trial) -> Result<()> {
    if stable_idle(port, id, trial)? {
        return Ok(());
    }
    // The measured test fixture can return to the other idle input in
    // an emergency. Autonomous invocation never selects another source.
    if (trial != Trial::Short || std::env::var_os("C5_TRIAL_IDENTITY").is_some())
        && foreground()? == port.to_string()
        && owner()? == id
        && matches!(port, 1 | 3)
    {
        let other = if port == 1 { 3 } else { 1 };
        profile::launch(other)?;
        sleep(1650);
        if stable_idle(usize::from(other), id, trial)? {
            return Ok(());
        }
    }
    Err("failed to confirm quiet release")
}

// Only this child loads or releases the pinned image. It independently
// reconstructs the same rejection and socket, even if its parent dies.
pub(in crate::device) fn hold(trial: Trial) -> Result<()> {
    let rx = receive(std::io::stdin())?;
    compatible()?;
    idle::health()?;
    armed(&rx)?;
    let ticket = rx
        .recv_timeout(Duration::from_secs(3))
        .map_err(|_| "missing identity")?;
    let s = Snapshot::capture(true)?;
    let p = Proof::detect(&s, now().saturating_sub(20_000_000))?;
    check(p.ticket(&s)? == ticket, "different rejection")?;
    p.advancing(&s, 0, || p.context(&s, 0))?;
    p.check_stopped(&s)?;
    let start = now();
    insert(false)?;
    let original = idle::proof(&log(start)?)?;
    check(Snapshot::capture(true)? == s, "late audit state changed")?;
    p.fresh(&s)?;
    say("audited")?;
    check(
        rx.recv_timeout(Duration::from_secs(6)).as_deref() == Ok("confirmed"),
        "local insertion cancelled",
    )?;
    p.advancing(&s, 0, || Ok(()))?;
    p.check_stopped(&s)?;
    p.fresh(&s)?;
    with_driver(&original, |id| {
        let reason = if say("active").is_ok() {
            trial.wait(&rx, true)
        } else {
            "lost"
        };
        settle(p.port, id, trial)?;
        check(reason == "release", "autonomous guard expired")
    })?;
    say("removed")
}

fn listen(
    p: &Proof,
    s: &Snapshot,
    id: u64,
    mut heartbeat: impl FnMut() -> Result<()>,
) -> Result<()> {
    let t = now();
    let first = Frame::read(p.port)?.underflow()?;
    let mut next = t;
    let mut n = 0u32;
    loop {
        check(now() - t < 25_000_000, "end of lab window")?;
        let f = Frame::read(p.port)?;
        let good = p.binding(&f, s, id) == Some(p.slot)
            && f.decoders[p.slot][1..3] == ["1", "0"]
            && f.outputs.2[3] == "Pass-Through"
            && f.underflow()? == first;
        if !good {
            report(
                &json!({"drain":f.hdmi,"at":now(),"elapsed":now()-t,"decoders":f.decoders,
                "arc":f.outputs.2,"underflow":f.underflow()?}),
            )?;
            check(
                n >= 6
                    && now() - t >= 6_000_000
                    && f.owner == id
                    && f.edid == s.ports[p.port - 1]
                    && f.input1 == s.ports[0]
                    && foreground()? == s.front,
                "stream continuity lost",
            )?;
            // A source can stop sending samples before LG closes the slot.
            // Never count this interval as valid playback or try another Start.
            for _ in 0..12 {
                let end = Frame::read(p.port)?;
                check(
                    end.owner == id
                        && end.edid == s.ports[p.port - 1]
                        && end.input1 == s.ports[0]
                        && end.output(true),
                    "different session while draining",
                )?;
                if matches!(end.hdmi[2].as_str(), "PCM" | "NO_AUDIO") {
                    return report(&json!({"end_of_stream":end.hdmi,"at":now()}));
                }
                check(end.hdmi[2] == p.sig.name, "unexpected new stream")?;
                sleep(120);
            }
            return Err("output lost without source stop");
        }
        if now() >= next {
            let c = counters()?;
            check(
                c["calls_matched"] > 0 && c["input_starts"] == 1 && c["hd_status_accepts"] == 1,
                "unexpected restart",
            )?;
            heartbeat()?;
            check(
                foreground()? == s.front && services()? == s.services && menu()? == s.menu,
                "new playback context",
            )?;
            let a = Link::read(p.port)?;
            if p.link.generation != a.generation {
                sleep(100);
                check(
                    matches!(Frame::read(p.port)?.hdmi[2].as_str(), "PCM" | "NO_AUDIO"),
                    "changed transport",
                )?;
                continue;
            }
            n += 1;
            report(
                &json!({"sustained_us":now()-t,"at":now(),"port":p.port,"codec":p.sig.name,
                "id":id,"underflow":first,"audio_info":a.audio,"video_info":a.video}),
            )?;
            next = now() + 920_000;
        }
        sleep(115)
    }
}

fn recover(s: &Snapshot, p: &Proof, resident: Option<(&mut Guard, Trial)>) -> Result<()> {
    p.confirm_during(s, 0, "audit", || p.context(s, 0))?;
    p.check_stopped(s)?;
    report_frame("before_load", &Frame::read(p.port)?, p.slot, p.port)?;
    report(
        &json!({"standalone":true,"rejection_us":p.rejected,"at":now(),"port":p.port,"codec":p.sig.name,"slot":p.slot}),
    )?;
    let mut g = armed_guard(match resident.as_ref().map(|x| x.1) {
        Some(Trial::First) => "--c5-first-driver",
        Some(Trial::Standby) => "--c5-standby-driver",
        Some(Trial::Endurance) => "--c5-endurance-driver",
        _ => "--c5-rejoin-driver",
    })?;
    let outcome = (|| {
        g.send(&p.ticket(s)?)?;
        g.expect("audited", 10500)?;
        report(&json!({"audit_ready_us":now()}))?;
        p.confirm_during(s, 0, "insertion", || p.context(s, 0))?;
        p.check_stopped(s)?;
        g.send("confirmed")?;
        report(&json!({"insert_requested_us":now()}))?;
        g.expect("active", 9000)?;
        let id = owner()?;
        let since = now();
        check(id != 0, "inactive driver")?;
        report(&json!({"driver_ready_us":since,"id":id}))?;
        let attempt = Attempt {
            proof: Evidence::Tv(p),
            sig: p.sig,
            id,
            slot: p.slot,
            base: s,
            since,
        };
        if let Some((profile, trial)) = resident {
            crate::device::live::supervise(s, id, since, profile, &mut g, |engine| {
                attempt.work()?;
                engine.beat()?;
                report(
                    &json!({"recovered":p.sig.name,"port":p.port,"id":id,"at":now(),"slot":p.slot,"resident":true}),
                )?;
                if trial == Trial::Standby {
                    p.context(s, id)
                } else {
                    endurance::monitor(engine, p, trial == Trial::First)
                }
            })?;
            if trial == Trial::Standby {
                standby::monitor(s, p, id, profile, &mut g)?;
            }
            return Ok(());
        }
        attempt.work()?;
        g.send("tick")?;
        report(&json!({"recovered":p.sig.name,"port":p.port,"id":id,"at":now(),"slot":p.slot}))?;
        listen(p, s, id, || g.send("tick"))
    })();
    if let Err(reason) = outcome {
        let _ = report(&json!({"retry_error":reason,"at":now()}));
    }
    let removed = g.finish("removed");
    report(&json!({"removed":removed.is_ok(),"absent":absent()?,"result":outcome}))?;
    removed?;
    outcome
}

// Only the temporary hardware setup is specific to this measured pair of
// inputs. Never cycle eARC or restart any HDMI service to change the offer.
fn fixture(port: usize) -> Result<(&'static str, &'static str)> {
    match port {
        1 => Ok((STOCK1, profile::NEW1)),
        3 => Ok((STOCK3, profile::NEW3)),
        _ => Err("unmeasured test port"),
    }
}
fn setup_baseline() -> Result<Snapshot> {
    let s = baseline()?;
    for port in [1, 3] {
        check(
            s.ports[port - 1] == fixture(port)?.0,
            "need original full stock EDID",
        )?;
        profile::dynamic(&s.controls, true, port)?;
    }
    Ok(s)
}

// On a fresh boot LG may regenerate the still-unselected fourth socket
// when the model changes. Predict its exact contents from the original
// bytes, including CTA layout and checksums. Never publish to that socket.
const NATIVE4: &str = "35c6115a788519e03fdf75be691c61638800605c57d6c100d938b5085bf36427";
fn disconnected_offer(old: &str, proposed: &str, level: u8) -> bool {
    old == STOCK4 && proposed == NATIVE4 && level == 0
}
fn predict_empty(s: &Snapshot) -> Result<Option<String>> {
    use crate::device::edid::{plan, Offer};
    let index = driver_index(4)?;
    if s.ports[3] != STOCK4 || cable(index)? != 0 {
        return Ok(None);
    }
    let raw = edid_bytes(&text(&format!("/proc/lg/hdmi20/port{index}/edid"))?)?;
    let edit = plan(4, &raw, Offer::Hd)?;
    check(
        edit.before == s.ports[3] && disconnected_offer(&edit.before, &edit.after, cable(index)?),
        "unrecognized empty input profile",
    )?;
    Ok(Some(edit.after))
}
fn empty_unchanged(s: &Snapshot) -> Result<bool> {
    Ok(s.ports[3] != NATIVE4 || s.front == "4" || cable(driver_index(4)?)? == 0)
}
fn release_settings(base: &Snapshot) -> Result<()> {
    let deadline = now() + 39_000_000;
    while !absent()? {
        check(now() < deadline, "driver still active")?;
        sleep(220)
    }
    let mut restored = false;
    for _ in 0..3 {
        if profile::to_model(false).is_ok() {
            restored = true;
            break;
        }
        sleep(300);
    }
    check(
        restored && database()? == base.db && model()? == "TrueHD",
        "model restore failed",
    )?;
    profile::home()?;
    sleep(1250);
    for port in [1, 3] {
        let original = base.ports[port - 1].as_str();
        let current = edid(port)?;
        if current != original {
            check(
                current == fixture(port)?.1 && fixture(port)?.0 == original,
                "unknown current EDID",
            )?;
            profile::publish(base, port, &current, true, 0)?;
            sleep(2250);
        }
    }
    check(
        ports()? == base.ports
            && services()? == base.services
            && cache()? == base.cache
            && menu()? == base.menu
            && database()? == base.db
            && absent()?,
        "post-release profiles",
    )
}
pub(in crate::device) fn restore(trial: Trial) -> Result<()> {
    let base = setup_baseline()?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let _ = trial.wait(&rx, false);
    release_settings(&base)?;
    say("restored")
}
pub(in crate::device) fn observe() -> Result<()> {
    system()?;
    let s = Snapshot::capture(true)?;
    let port = selected(&s)?;
    let f = Frame::read(port)?;
    let a = Link::read(port)?;
    let t = now();
    sleep(240);
    let b = Link::read(port)?;
    let ok = a.advances(b, now() - t);
    let decision =
        Proof::detect(&s, now().saturating_sub(18_000_000)).and_then(|p| p.context(&s, 0));
    report(
        &json!({"source":port,"hdmi":f.hdmi,"decoders":f.decoders,"audio_info":[a.audio,b.audio],
        "video_info":[a.video,b.video],"progress":ok,"generation":a.generation,"decision":decision,
        "driver_absent":s.absent,"model":s.model,"ports":s.ports,"menu":s.menu}),
    )?;
    Ok(())
}
pub(in crate::device) fn rehearse() -> Result<()> {
    let base = setup_baseline()?;
    let _ = arguments()?;
    checked_image()?;
    for key in ["Adec Codec", "Adec Start"] {
        mixer_read(key, 4)?;
    }
    mixer_read(ROUTE, 5)?;
    for key in ["Adec0 Info", "Adec1 Info"] {
        mixer_read(key, 22)?;
    }
    observe()?;
    check(
        Proof::detect(&base, now().saturating_sub(18_000_000)).is_err(),
        "PCM must skip",
    )?;
    let g = armed_guard("--c5-rejoin-guard")?;
    g.finish("restored")?;
    armed_guard("--c5-first-guard")?.finish("restored")?;
    armed_guard("--c5-endurance-guard")?.finish("restored")?;
    armed_guard("--c5-standby-guard")?.finish("restored")?;
    home_clean(&base)
}
// Start a fresh process *after* LG's failed Start. The optional lab
// identity can veto a different candidate, never authorize a retry.
pub(in crate::device) fn once() -> Result<()> {
    let started = now();
    compatible()?;
    idle::health()?;
    checked_image()?;
    let s = Snapshot::capture(true)?;
    let p = Proof::detect(&s, first::lower_bound(0, started))?;
    check(p.rejected < started, "expected preexisting rejection")?;
    if let Some(expected) = std::env::var_os("C5_TRIAL_IDENTITY") {
        check(
            expected == std::ffi::OsStr::new(&p.ticket(&s)?),
            "source changed before launch",
        )?;
    }
    report(&json!({"worker_started":started,"rejected":p.rejected,"port":p.port}))?;
    recover(&s, &p, None)
}
pub(in crate::device) fn trial(secondary: bool) -> Result<()> {
    fixture_run(secondary, Trial::Short)
}
pub(in crate::device) fn first_stream() -> Result<()> {
    fixture_run(true, Trial::First)
}
pub(in crate::device) fn endurance() -> Result<()> {
    fixture_run(true, Trial::Endurance)
}
pub(in crate::device) fn standby() -> Result<()> {
    fixture_run(true, Trial::Standby)
}
fn fixture_run(secondary: bool, trial: Trial) -> Result<()> {
    let base = setup_baseline()?;
    let port = if secondary { 3 } else { 1 };
    let (stock, target) = fixture(port)?;
    let mut g = armed_guard(match trial {
        Trial::First => "--c5-first-guard",
        Trial::Endurance => "--c5-endurance-guard",
        Trial::Standby => "--c5-standby-guard",
        Trial::Short => "--c5-rejoin-guard",
    })?;
    let run = (|| {
        check(setup_baseline()? == base, "stock changed during setup")?;
        if secondary {
            profile::launch(3)?;
            sleep(3350);
        }
        let before = Snapshot::capture(true)?;
        check(
            selected(&before)? == port
                && before.ports == base.ports
                && signatures(&before, &base)
                && before.model == "TrueHD"
                && before.absent
                && before.db == base.db,
            "setup context changed",
        )?;
        let predicted = predict_empty(&before)?;
        profile::to_model(true)?;
        g.send("tick")?;
        let mut expected = before.clone();
        expected.model = profile::TRIAL.into();
        expected.db[1] = profile::CHANGED.into();
        let readback = Snapshot::capture(true)?;
        if predicted.as_ref() == Some(&readback.ports[3]) && empty_unchanged(&readback)? {
            expected.ports[3].clone_from(&readback.ports[3]);
            report(&json!({"lg_generated_empty":4,"digest":expected.ports[3]}))?;
        }
        if readback != expected {
            let previous = json!(expected);
            let observed = json!(readback);
            let mut diff = json!({});
            for (field, value) in previous.as_object().ok_or("snapshot shape")? {
                if *value != observed[field] {
                    diff[field] = json!([value, observed[field]]);
                }
            }
            report(&json!({"model_transition_delta":diff}))?;
            return Err("unexpected model transition");
        }
        profile::publish(&base, port, stock, false, 0)?;
        sleep(2400);
        let s = Snapshot::capture(true)?;
        expected.ports[port - 1] = target.into();
        check(
            s.ports == expected.ports
                && empty_unchanged(&s)?
                && s.owner == 0
                && s.absent
                && s.services == base.services
                && s.db == expected.db
                && s.model == expected.model
                && s.menu == base.menu
                && s.cache == base.cache
                && s.receiver["caps"] == base.receiver["caps"]
                && s.enhanced
                && selected(&s)? == port,
            "different input profile",
        )?;
        let _ = Link::read(port)?;
        g.send("tick")?;
        let after = now();
        report(
            &json!({"await_source":port,"at":after,"driver_absent":true,"edid":target,"model":s.model}),
        )?;
        let mut next_tick = after;
        let limit = if trial == Trial::First {
            96_000_000
        } else {
            52_000_000
        };
        let p = first::wait(&s, after, |at| {
            // The test harness owns both the lease and the waiting limit.
            check(at - after < limit, "first stream lab deadline")?;
            if at >= next_tick {
                g.send("tick")?;
                next_tick = at + 4_000_000;
            }
            Ok(())
        })?;
        g.send("tick")?;
        if trial != Trial::Short {
            check(
                trial != Trial::Endurance || p.sig.code == 48,
                "need DTS core first",
            )?;
            return recover(&s, &p, Some((&mut g, trial)));
        }
        #[cfg(feature = "boot-lab")]
        if let (true, Some(mode @ ("--c5-boot-gap" | "--c5-boot-gap-extra"))) =
            (secondary, std::env::args().nth(1).as_deref())
        {
            use crate::device::launcher::{boot_lab, Policy};
            let extra = mode == "--c5-boot-gap-extra";
            let policy = if (p.sig.code == 48) != extra {
                Policy::PowerOn
            } else {
                Policy::FirstStream
            };
            return boot_lab::run(&p.ticket(&s)?, p.rejected, policy, extra);
        }
        let status = Command::new("/proc/self/exe")
            .arg("--c5-rejoin-once")
            .env_clear()
            .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
            .env("LANG", "C")
            .env("C5_TRIAL_IDENTITY", p.ticket(&s)?)
            .stdin(std::process::Stdio::null())
            .status()
            .map_err(|_| "recovery worker launch")?;
        check(status.success(), "recovery worker failed")
    })();
    let _ = report(&json!({"local_result":run,"release":true}));
    let restored = g.finish("restored");
    sleep(1300);
    let end = home_clean(&base);
    restored?;
    end?;
    run
}
#[cfg(test)]
pub(super) mod tests;
