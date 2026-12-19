//! Bounded audio recovery. The original peer-assisted test uses HDMI 3.
//! The local worker binds to the current input and requires no peer replies.
use super::*;
use guard::{armed, armed_guard, await_release, receive, say, Guard};
use std::sync::mpsc::Receiver;
pub(in crate::device) mod local;
const PORT: usize = 3;
const ROUTE: &str = "Sndout EARC Outputtype";
const FALLBACK: [u32; 5] = [2, 1, 0, 0, 1];

#[derive(Clone, Copy)]
struct Signal {
    name: &'static str,
    rate: &'static str,
    code: u32,
    guard: &'static str,
}
fn signal(hd: bool) -> Signal {
    if hd {
        Signal {
            name: "DTS_HD",
            rate: "192000",
            code: 51,
            guard: "--c5-late-hd",
        }
    } else {
        Signal {
            name: "DTS",
            rate: "48000",
            code: 48,
            guard: "--c5-late-core",
        }
    }
}
fn bound(
    f: &Frame,
    port: usize,
    id: u64,
    sig: Signal,
    selected: &str,
    first: &str,
) -> Option<usize> {
    if !(f.owner == id
        && f.edid == selected
        && f.input1 == first
        && f.output(true)
        && f.clocked()
        && f.hdmi[2] == sig.name
        && f.hdmi[3] == sig.rate
        && f.decoders.len() == 2)
    {
        return None;
    }
    let key = format!("HDMI_PORT{}", driver_index(port).ok()?);
    let mut slots = f
        .decoders
        .iter()
        .enumerate()
        .filter(|(_, d)| d[0] == key && d[5] == "1");
    let (slot, _) = slots.next()?;
    (slots.next().is_none() && f.decoders[1 - slot][1] == "0").then_some(slot)
}
fn refused(f: &Frame, id: u64, sig: Signal) -> Option<usize> {
    let slot = bound(f, PORT, id, sig, STOCK3, STOCK1)?;
    let d = &f.decoders[slot];
    (d[1] == "0" && d[2] == "1" && d[3] == "UNKNOWN").then_some(slot)
}
fn signatures(s: &Snapshot, base: &Snapshot) -> bool {
    s.services == base.services
        && s.menu == base.menu
        && s.display == base.display
        && s.pins == base.pins
        && s.cache == base.cache
        && s.taint == base.taint
        && s.enhanced
        && s.ports[..2] == base.ports[..2]
        && s.ports[3] == base.ports[3]
        && s.receiver["caps"] == base.receiver["caps"]
        && s.receiver["port"] == 2
}
fn baseline() -> Result<Snapshot> {
    compatible()?;
    idle::health()?;
    let s = Snapshot::capture(true)?;
    if s.ports[2] == profile::REDUCED3 {
        check(s == idle::stock(false)?, "initial HDMI list changed")?;
    } else {
        let mut stock = s.clone();
        if s.ports[3] == idle::SELECTED4 {
            stock.ports[3] = STOCK4.into();
        }
        stock.stock()?;
    }
    check(
        s.enhanced
            && s.front == "1"
            && s.menu == ORDINARY
            && s.db == [DB, FACTORY]
            && s.absent
            && s.owner == 0
            && s.model == "TrueHD"
            && s.pins == [1, 1],
        "late preimage",
    )?;
    audio::stable_fixture_pcm()?;
    Ok(s)
}
fn home_clean(base: &Snapshot) -> Result<()> {
    let s = baseline()?;
    check(
        signatures(&s, base)
            && (s.ports[2] == base.ports[2]
                || (base.ports[2] == profile::REDUCED3 && s.ports[2] == STOCK3)),
        "changed configuration",
    )?;
    report(
        &json!({"restored":true,"model":s.model,"db":s.db,"ports":s.ports,"front":s.front,
     "driver_absent":s.absent,"services":s.services,"pcm":true,"cache":s.cache,"taint":s.taint}),
    )
}
fn context(s: &Snapshot, id: u64) -> Result<()> {
    check(
        owner()? == id
            && s.services == services()?
            && menu()? == ORDINARY
            && model()? == profile::TRIAL
            && database()? == [DB, profile::CHANGED]
            && receiver_on("3")?.1 == s.receiver
            && pins()? == [1, 1]
            && foreground()? == "3"
            && ports()? == s.ports
            && owner()? == id,
        "test context changed",
    )
}
// Restore the one owned setting even on loss of the controller or SSH.
// In the absence of the trial value to_model(false) does no write.
pub(in crate::device) fn model_hold() -> Result<()> {
    let s = baseline()?;
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let start = now();
    let _ = await_release(&rx, start, start + 136_000_000, 48_000_000);
    let mut restored = false;
    for _ in 0..100 {
        if absent()? && profile::to_model(false).is_ok() {
            restored = true;
            break;
        }
        sleep(320);
    }
    check(restored, "model release failed")?;
    profile::home()?;
    check(
        database()? == s.db && model()? == "TrueHD",
        "model release readback",
    )?;
    say("restored")
}
fn pcm3(f: &Frame, id: u64) -> bool {
    f.owner == id
        && f.edid == STOCK3
        && f.input1 == STOCK1
        && f.output(true)
        && f.clocked()
        && f.hdmi[2..4] == ["PCM", "48000"]
        && f.decoders.iter().filter(|d| d[1] == "1").count() == 1
        && f.decoders
            .iter()
            .any(|d| d[0] == "HDMI_PORT1" && d[1..4] == ["1", "0", "PCM"] && d[5] == "1")
}
fn quiet_release(id: u64) -> Result<()> {
    for _ in 0..12 {
        let f = Frame::read(PORT)?;
        if pcm3(&f, id) || (f.owner == id && f.decoders.iter().all(|d| d[1] == "0")) {
            return Ok(());
        }
        sleep(160);
    }
    // Last resort on source or controller failure. Let LG close its own slot.
    if foreground()? == "3" && owner()? == id {
        profile::home()?;
    }
    stable_pcm(true, id).map(|_| ())
}
pub(in crate::device) fn hold(hd: bool) -> Result<()> {
    let sig = signal(hd);
    let rx = receive(std::io::stdin())?;
    compatible()?;
    idle::health()?;
    let s = Snapshot::capture(true)?;
    check(
        s.absent && s.owner == 0 && s.ports[2] == STOCK3 && s.ports[0] == STOCK1 && s.enhanced,
        "audit owner",
    )?;
    context(&s, 0)?;
    let f = Frame::read(PORT)?;
    let slot = refused(&f, 0, sig).ok_or("no stopped decoder")?;
    armed(&rx)?;
    let start = now();
    insert(false)?;
    let original = idle::proof(&log(start)?)?;
    check(
        absent()?
            && Snapshot::capture(true)? == s
            && refused(&Frame::read(PORT)?, 0, sig) == Some(slot),
        "late diagnostic return",
    )?;
    say("audited")?;
    check(
        rx.recv_timeout(Duration::from_secs(4)).as_deref() == Ok("confirmed"),
        "source did not confirm",
    )?;
    check(
        refused(&Frame::read(PORT)?, 0, sig) == Some(slot)
            && foreground()? == "3"
            && pins()? == [1, 1],
        "input moved",
    )?;
    with_driver(&original, |id| {
        let begin = now();
        let ready = say("active");
        let why = if ready.is_ok() {
            await_release(&rx, begin, begin + 24_000_000, 17_000_000)
        } else {
            "lost"
        };
        if why != "release" {
            sleep(3700);
        }
        quiet_release(id)?;
        check(why == "release", "driver guard expired")
    })?;
    say("removed")
}
fn mixer_read(key: &str, n: usize) -> Result<Vec<u32>> {
    let text = command(
        "/usr/bin/amixer",
        &["-c0", "cget", &format!("name={key}")],
        2,
    )?;
    check(
        text.lines()
            .next()
            .is_some_and(|l| l.ends_with(&format!("iface=MIXER,name='{key}'")))
            && text.contains(&format!("type=INTEGER,access=rw------,values={n},")),
        "mixer identity",
    )?;
    let v: Vec<u32> = text
        .lines()
        .find_map(|l| l.trim().strip_prefix(": values="))
        .ok_or("missing mixer readback")?
        .split(',')
        .map(|x| x.parse().map_err(|_| "bad mixer field"))
        .collect::<Result<_>>()?;
    check(v.len() == n, "mixer shape")?;
    Ok(v)
}
fn info(slot: usize, port: usize) -> Result<Vec<u32>> {
    let values = mixer_read(
        if slot == 0 {
            "Adec0 Info"
        } else {
            "Adec1 Info"
        },
        22,
    )?;
    check(
        slot < 2 && values[0] == slot as u32 && values[5] == 5 + u32::from(driver_index(port)?),
        "ALSA input owner",
    )?;
    Ok(values)
}
fn rejection(lines: &str, start: u64, slot: usize, code: u32) -> bool {
    let mut bad = None;
    for line in lines.lines() {
        let Some(t) = crate::output::stamp(line) else {
            continue;
        };
        if t <= start {
            continue;
        }
        if line.contains("alsa_decoder_codec")
            && line.contains(&format!("codec {code} ("))
            && line.contains("is not supp")
        {
            bad = Some(t)
        }
        if line.contains("alsa_decoder_start")
            && line.contains("codec is not set")
            && line.contains(&format!("index {slot} "))
            && bad.is_some_and(|v| t >= v && t - v < 150_000)
        {
            return true;
        }
    }
    false
}
fn challenge(rx: &Receiver<String>, request: &str, stage: &str) -> Result<()> {
    report(&json!({"request":request,"stage":stage,"at":now()}))?;
    let deadline = if request == "prove" { 1700 } else { 7700 };
    let reply = rx
        .recv_timeout(Duration::from_millis(deadline))
        .map_err(|_| "source deadline")?;
    check(reply == format!("{request} {stage}"), "source cancelled")
}
fn report_frame(when: &str, f: &Frame, slot: usize, port: usize) -> Result<()> {
    report(
        &json!({"stage":when,"at":f.end,"hdmi":f.hdmi,"slot":slot,"decoders":f.decoders,
  "arc":f.outputs.2,"earc":f.outputs.3,"underflow":f.underflow()?,"owner":f.owner,"output":mixer_read(ROUTE,5)?,
  "info":info(slot,port)?[..6],"port":port}),
    )
}

// ALSA element writes are fixed to the same request forms as the decoder.
// Never pass a control name, port, codec number or mixer data over stdin.
#[derive(Clone, Copy, Debug)]
enum Action {
    Select,
    Start,
    Refresh,
}
fn allowed(a: Action, state: &[u32], code: u32, matched: u64, events: u64, route: &[u32]) -> bool {
    if !matches!(code, 48 | 51) || state.len() != 22 || matched != 0 || events != 0 {
        return false;
    }
    match a {
        Action::Select => state[1..5] == [0, 0, 0, 0],
        Action::Start => state[1..3] == [0, code],
        Action::Refresh => state[1..3] == [1, code] && route == FALLBACK,
    }
}
enum Evidence<'a> {
    Peer(&'a Receiver<String>),
    Tv(&'a local::Proof),
}
struct Attempt<'a> {
    proof: Evidence<'a>,
    sig: Signal,
    id: u64,
    slot: usize,
    base: &'a Snapshot,
    since: u64,
}
#[derive(PartialEq, Eq, Debug)]
enum RouteState {
    Waiting,
    Fallback,
    Routing,
    Accepted,
}

// The observation window starts from structured state. Only the final
// read-only proof requires the matching LG format setter and callback.
fn output_ready(state: RouteState, started: &str, mute: &str, output: &str, earc: &str) -> bool {
    state == RouteState::Accepted
        && started == "1"
        && mute == "0"
        && output == "Pass-Through"
        && earc == "On"
}
fn route_state(c: &crate::Stats, stable_fallback: bool) -> Result<RouteState> {
    check(
        c["gate_open"] == 1
            && c["app_route"] == 0
            && c["input_starts"] <= 1
            && c["hd_status_accepts"] <= 1,
        "changed retry route",
    )?;
    Ok(
        match (
            c["input_starts"],
            c["calls_matched"],
            c["hd_status_accepts"],
        ) {
            (1, 0, 0) if stable_fallback => RouteState::Fallback,
            (_, 0, 0) => RouteState::Waiting,
            (1, 1.., 1) => RouteState::Accepted,
            _ => RouteState::Routing,
        },
    )
}

impl Attempt<'_> {
    fn port(&self) -> usize {
        match self.proof {
            Evidence::Peer(_) => PORT,
            Evidence::Tv(p) => p.port,
        }
    }
    fn check_session(&self) -> Result<()> {
        match self.proof {
            Evidence::Peer(_) => context(self.base, self.id),
            Evidence::Tv(p) => p.context(self.base, self.id),
        }
    }
    fn confirm(&self, stage: &str) -> Result<()> {
        match self.proof {
            Evidence::Peer(rx) => challenge(rx, "prove", stage),
            Evidence::Tv(p) => p.progress(self.base, self.id, stage),
        }
    }
    fn frame(&self) -> Result<Frame> {
        let port = self.port();
        let f = Frame::read(port)?;
        let active = match self.proof {
            Evidence::Peer(_) => bound(&f, PORT, self.id, self.sig, STOCK3, STOCK1),
            Evidence::Tv(p) => p.binding(&f, self.base, self.id),
        };
        check(active == Some(self.slot), "changed HDMI source")?;
        Ok(f)
    }
    fn perform(&self, a: Action) -> Result<()> {
        let (name, words) = match a {
            Action::Select => ("Adec Codec", format!("{},{},0,0", self.slot, self.sig.code)),
            Action::Start => ("Adec Start", format!("{},0,0,0", self.slot)),
            Action::Refresh => (ROUTE, "2,1,0,0,1".to_owned()),
        };
        // Load-independent observations and a fresh source receipt precede each request.
        let n = if matches!(a, Action::Refresh) { 5 } else { 4 };
        let stage = name.split_whitespace().last().ok_or("action")?;
        let inspect = || {
            self.check_session()?;
            mixer_read(name, n).map(|_| ())
        };
        match self.proof {
            Evidence::Peer(_) => {
                inspect()?;
                self.confirm(stage)?;
            }
            Evidence::Tv(p) => p.confirm_during(self.base, self.id, stage, inspect)?,
        }
        let t = now();
        let mix = mixer_read(ROUTE, 5)?;
        let c = counters()?;
        let state = info(self.slot, self.port())?;
        let f = self.frame()?;
        check(
            allowed(
                a,
                &state,
                self.sig.code,
                c["calls_matched"],
                c["hd_status_accepts"],
                &mix,
            ) && c["app_route"] == 0
                && c["selftest_passed"] == 1
                && c["gate_open"] == 1
                && c["input_starts"] == u64::from(matches!(a, Action::Refresh))
                && f.decoders[self.slot][1]
                    == if matches!(a, Action::Refresh) {
                        "1"
                    } else {
                        "0"
                    }
                && (matches!(a, Action::Refresh) || f.decoders[self.slot][2] == "1")
                && f.end - t < 350_000
                && f.end - self.since < 11_000_000,
            "retry precondition",
        )?;
        let result = command(
            "/usr/bin/amixer",
            &["-c0", "-q", "cset", &format!("name={name}"), &words],
            2,
        );
        report(
            &json!({"action":format!("{a:?}"),"ok":result.is_ok(),"at":now(),"slot":self.slot}),
        )?;
        result.map(|_| ())
    }
    // A completed load handshake includes owner, self tests, registrations
    // and initial counters. Only the legacy peer test uses the fixed delay.
    fn after_load(&self) -> Result<Frame> {
        if matches!(self.proof, Evidence::Peer(_)) {
            sleep(810);
        }
        self.frame()
    }
    // An unambiguous muted PCM fallback after Start can be recognized
    // before the old timeout. Require two matching fallback states, plus
    // the independent context and mixer checks immediately before cset.
    fn fallback(&self) -> Result<Option<u64>> {
        let f = self.frame()?;
        let c = counters()?;
        if f.decoders[self.slot][1..4] != ["1", "1", "UNKNOWN"]
            || f.outputs.2[3] != "PCM"
            || c["input_starts"] != 1
            || c["input_properties"] == 0
            || c["gate_open"] != 1
            || c["app_route"] != 0
            || c["calls_matched"] != 0
            || c["hd_status_accepts"] != 0
        {
            return Ok(None);
        }
        let state = info(self.slot, self.port())?;
        let route = mixer_read(ROUTE, 5)?;
        if !allowed(
            Action::Refresh,
            &state,
            self.sig.code,
            c["calls_matched"],
            c["hd_status_accepts"],
            &route,
        ) {
            return Ok(None);
        }
        Ok(Some(f.underflow()?))
    }
    fn await_route(&self) -> Result<()> {
        let start = now();
        if let Evidence::Tv(p) = self.proof {
            if p.event_driven() {
                // Wait for LG's own route or corroborate the muted fallback
                // on both sides of advancing audio and video packets. A
                // timeout alone must never trigger an output refresh.
                while now().saturating_sub(start) < 3_000_000 {
                    let fallback = if let Some(before) = self.fallback()? {
                        p.progress(self.base, self.id, "route pending")?;
                        self.fallback()? == Some(before)
                    } else {
                        false
                    };
                    if route_state(&counters()?, fallback)? != RouteState::Waiting {
                        return Ok(());
                    }
                    sleep(45);
                }
                return Err("no route or confirmed muted fallback");
            }
        }
        if matches!(self.proof, Evidence::Tv(_)) {
            if let Some(under) = self.fallback()? {
                sleep(150);
                if self.fallback()? == Some(under) {
                    return report(&json!({"stable_fallback_us":now()-start}));
                }
            }
        }
        sleep(1250_u64.saturating_sub((now() - start) / 1000));
        Ok(())
    }
    fn await_output(&self) -> Result<()> {
        if !matches!(self.proof, Evidence::Tv(p) if p.event_driven()) {
            sleep(950);
            return Ok(());
        }
        let start = now();
        while now().saturating_sub(start) < 3_000_000 {
            let f = self.frame()?;
            let slot = &f.decoders[self.slot];
            if output_ready(
                route_state(&counters()?, false)?,
                &slot[1],
                &slot[2],
                &f.outputs.2[3],
                &f.outputs.3[0],
            ) {
                return Ok(());
            }
            sleep(45);
        }
        Err("no matching unmuted eARC output")
    }
    fn work(&self) -> Result<()> {
        let f = self.after_load()?;
        report_frame("after_load", &f, self.slot, self.port())?;
        if f.decoders[self.slot][1..4] == ["0", "1", "UNKNOWN"] {
            self.perform(Action::Select)?;
            // No network dependency is needed to clean up if the second step is cancelled.
            self.perform(Action::Start)?;
            self.await_route()?;
            let current = self.frame()?;
            report_frame("after_start", &current, self.slot, self.port())?;
            let c = counters()?;
            report(&json!({"after_start":c}))?;
            if c["hd_status_accepts"] == 0 && c["calls_matched"] == 0 {
                self.perform(Action::Refresh)?;
            }
        }
        self.await_output()?;
        let mut under = None;
        for i in 0..8 {
            let f = self.frame()?;
            if i == 0 || i == 7 {
                report_frame("observation", &f, self.slot, self.port())?;
            }
            check(
                f.decoders[self.slot][1..3] == ["1", "0"],
                "missing live unmuted decoder",
            )?;
            let value = f.underflow()?;
            check(under.is_none_or(|old| old == value), "output underflow")?;
            under = Some(value);
            sleep(200);
        }
        match self.proof {
            Evidence::Peer(_) => self.confirm("complete")?,
            Evidence::Tv(p) => p.playback(self.base, self.id)?,
        }
        let logs = log(self.since)?;
        let c = counters()?;
        let cb = crate::output::verify(&logs, self.since, now(), self.sig.name, self.slot, true);
        let evidence: Vec<_> = logs
            .iter()
            .filter(|l| {
                l.contains("hd status codec=")
                    || l.contains("pass match index=")
                    || l.contains("eARC Output Format :")
                    || l.contains("_cb_output_status") && l.contains(" ARC ")
            })
            .take(12)
            .collect();
        report(&json!({"status":cb,"trace":evidence,"counters":c}))?;
        cb?;
        check(
            c["input_starts"] == 1
                && c["calls_matched"] > 0
                && c["overrides"] > 0
                && c["hd_status_accepts"] == 1
                && c["input_properties"] > 0
                && c["app_route"] == 0
                && info(self.slot, self.port())?[1..3] == [1, self.sig.code],
            "DTS confirmation",
        )?;
        self.check_session()?;
        idle::health()
    }
}
fn await_pcm(id: u64) -> Result<()> {
    let limit = now() + 4_500_000;
    loop {
        let f = Frame::read(PORT)?;
        if pcm3(&f, id) {
            sleep(160);
            if pcm3(&Frame::read(PORT)?, id) {
                return Ok(());
            }
        }
        check(now() < limit, "HDMI 3 PCM trailer missing")?;
        sleep(130)
    }
}
fn run_stream(
    rx: &Receiver<String>,
    s: &Snapshot,
    sig: Signal,
    model_guard: &mut Guard,
) -> Result<()> {
    context(s, 0)?;
    model_guard.send("tick")?;
    let t = now();
    challenge(rx, "source", sig.name)?;
    let mut slot = None;
    for _ in 0..22 {
        let f = Frame::read(PORT)?;
        if let Some(i) = refused(&f, 0, sig) {
            if slot == Some(i) {
                break;
            }
            slot = Some(i)
        } else {
            slot = None;
        }
        sleep(180)
    }
    let f = Frame::read(PORT)?;
    report(
        &json!({"stage":"source","hdmi":f.hdmi,"decoders":f.decoders,"arc":f.outputs.2,"earc":f.outputs.3,"format":sig.name,"at":f.end}),
    )?;
    let idx = slot.ok_or("no rejected input")?;
    check(refused(&f, 0, sig) == Some(idx), "unsettled decoder")?;
    report_frame("before_load", &f, idx, PORT)?;
    let lines = command("dmesg", &[], 2)?;
    let rejected = rejection(&lines, t, idx, sig.code);
    let proof: Vec<_> = lines
        .lines()
        .filter(|l| {
            crate::output::stamp(l).is_some_and(|at| at > t)
                && (l.contains("alsa_decoder_codec") || l.contains("alsa_decoder_start"))
        })
        .take(6)
        .collect();
    report(&json!({"rejection":rejected,"proof":proof,"since":t}))?;
    check(rejected, "no fresh codec rejection")?;
    challenge(rx, "prove", "audit")?;
    let mut g = armed_guard(sig.guard)?;
    let active = (|| {
        g.expect("audited", 10000)?;
        challenge(rx, "prove", "insertion")?;
        g.send("confirmed")?;
        g.expect("active", 9000)?;
        let id = owner()?;
        let since = now();
        check(id != 0, "driver unavailable")?;
        let task = Attempt {
            proof: Evidence::Peer(rx),
            sig,
            id,
            slot: idx,
            base: s,
            since,
        };
        let result = task.work();
        if result.is_err() {
            let _ = report(
                &json!({"stopped_at":result.err(),"counters":counters().ok(),"mixer":mixer_read(ROUTE,5).ok(),"state":info(idx,PORT).ok()}),
            );
        }
        g.send("tick")?;
        challenge(rx, "pcm", sig.name)?;
        await_pcm(id)?;
        result
    })();
    let removed = g.finish("removed");
    report(
        &json!({"test":sig.name,"outcome":active,"removed":removed.is_ok(),"absent":absent()?}),
    )?;
    removed?;
    check(absent()?, "still loaded")?;
    challenge(rx, "stop", sig.name)?;
    idle::health()?;
    active
}
pub(in crate::device) fn rehearse() -> Result<()> {
    let base = baseline()?;
    let _ = arguments()?;
    for key in ["Adec Codec", "Adec Start"] {
        mixer_read(key, 4)?;
    }
    mixer_read(ROUTE, 5)?;
    for key in ["Adec0 Info", "Adec1 Info"] {
        mixer_read(key, 22)?;
    }
    let g = armed_guard("--c5-late-model")?;
    g.finish("restored")?;
    home_clean(&base)
}
pub(in crate::device) fn trial() -> Result<()> {
    let rx = receive(std::io::stdin())?;
    let base = baseline()?;
    let mut mg = armed_guard("--c5-late-model")?;
    let result = (|| {
        check(baseline()? == base, "changed preimage")?;
        profile::launch(3)?;
        sleep(3800);
        let stock = Snapshot::capture(true)?;
        report(
            &json!({"front":stock.front,"ports":stock.ports,"templates":stock.receiver["templates"],"menu":stock.menu,"model":stock.model}),
        )?;
        check(
            stock.front == "3"
                && stock.ports[2] == STOCK3
                && stock.owner == 0
                && stock.absent
                && signatures(&stock, &base)
                && stock.model == "TrueHD"
                && stock.db == base.db
                && stock.receiver["templates"][2] == profile::EARLY,
            "unstable HDMI 3",
        )?;
        challenge(&rx, "pcm", "baseline")?;
        await_pcm(0)?;
        challenge(&rx, "stop", "baseline")?;
        mg.send("tick")?;
        check(stock == Snapshot::capture(true)?, "stock selection changed")?;
        profile::to_model(true)?;
        let mut session = stock.clone();
        session.db[1] = profile::CHANGED.into();
        session.model = profile::TRIAL.into();
        let changed = Snapshot::capture(true)?;
        report(
            &json!({"model":changed.model,"ports":changed.ports,"templates":changed.receiver["templates"],"sole_change":session==changed}),
        )?;
        check(changed == session, "unexpected profile change")?;
        for hd in [false, true] {
            run_stream(&rx, &session, signal(hd), &mut mg)?;
            sleep(600);
        }
        Ok(())
    })();
    let _ = report(&json!({"release":true,"trial":result}));
    let back = mg.finish("restored");
    sleep(2400);
    home_clean(&base)?;
    back?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wait_for_confirmed_unmuted_passthrough_without_polling_the_log() {
        use RouteState::*;
        assert!(output_ready(Accepted, "1", "0", "Pass-Through", "On"));
        for state in [Waiting, Fallback, Routing] {
            assert!(!output_ready(state, "1", "0", "Pass-Through", "On"));
        }
        for (a, b, c, d) in [
            ("0", "0", "Pass-Through", "On"),
            ("1", "1", "Pass-Through", "On"),
            ("1", "0", "PCM", "On"),
            ("1", "0", "Pass-Through", "Off"),
        ] {
            assert!(!output_ready(Accepted, a, b, c, d));
        }
    }
    #[test]
    fn route_requires_evidence_and_never_refreshes_a_partial_acceptance() {
        let mut c = crate::Stats::from([
            ("input_starts".into(), 0),
            ("calls_matched".into(), 0),
            ("hd_status_accepts".into(), 0),
            ("gate_open".into(), 1),
            ("app_route".into(), 0),
        ]);
        assert_eq!(route_state(&c, true).unwrap(), RouteState::Waiting);
        c.insert("input_starts".into(), 1);
        assert_eq!(route_state(&c, false).unwrap(), RouteState::Waiting);
        assert_eq!(route_state(&c, true).unwrap(), RouteState::Fallback);
        for (matched, accepted, expected) in [
            (1, 0, RouteState::Routing),
            (0, 1, RouteState::Routing),
            (2, 1, RouteState::Accepted),
        ] {
            c.insert("calls_matched".into(), matched);
            c.insert("hd_status_accepts".into(), accepted);
            assert_eq!(route_state(&c, true).unwrap(), expected);
        }
        for (key, value) in [
            ("input_starts", 2),
            ("hd_status_accepts", 2),
            ("gate_open", 0),
            ("app_route", 1),
        ] {
            let mut bad = c.clone();
            bad.insert(key.into(), value);
            assert!(route_state(&bad, true).is_err());
        }
    }
    #[test]
    fn never_cross_another_slot_or_format() {
        let sig = signal(false);
        let f = Frame {
            begin: 1,
            end: 2,
            owner: 10,
            hdmi: ["1", "1", "DTS", "48000", "1", "1"].map(str::to_owned),
            decoders: vec![
                ["HDMI_PORT1", "0", "1", "UNKNOWN", "0", "1"].map(str::to_owned),
                ["HDMI_PORT3", "0", "1", "PCM", "0", "1"].map(str::to_owned),
            ],
            outputs: (
                1,
                ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(str::to_owned),
                ["1", "1", "0", "PCM", "1", "2"].map(str::to_owned),
                ["On", "1", "2"].map(str::to_owned),
            ),
            arc_on: "0".into(),
            arc_fields: Value::Null,
            optic_fields: Value::Null,
            edid: STOCK3.into(),
            input1: STOCK1.into(),
        };
        assert_eq!(refused(&f, 10, sig), Some(0));
        local::tests::release_states(&f);
        for port in 1..=4 {
            let mut x = f.clone();
            x.decoders[0][0] = format!("HDMI_PORT{}", 4 - port);
            x.decoders[1][5] = "0".into();
            assert_eq!(bound(&x, port, 10, sig, STOCK3, STOCK1), Some(0));
            assert_eq!(bound(&x, port, 10, sig, "other", STOCK1), None);
            assert_eq!(bound(&x, port, 10, sig, STOCK3, "other"), None);
            assert_eq!(bound(&x, port % 4 + 1, 10, sig, STOCK3, STOCK1), None);
        }
        assert_eq!(refused(&f, 11, sig), None);
        assert_eq!(refused(&f, 10, signal(true)), None);
        let mut hd = f.clone();
        hd.hdmi[2] = "DTS_HD".into();
        hd.hdmi[3] = "192000".into();
        hd.decoders.swap(0, 1);
        assert_eq!(refused(&hd, 10, signal(true)), Some(1));
        for n in 0..10 {
            let mut x = f.clone();
            match n {
                0 => x.decoders[1][1] = "1".into(),
                1 => x.decoders[1][0] = "HDMI_PORT1".into(),
                2 => x.hdmi[2] = "PCM".into(),
                3 => x.hdmi[5] = "0".into(),
                4 => x.decoders[0][1] = "1".into(),
                5 => x.decoders[0][2] = "0".into(),
                6 => x.decoders[0][5] = "0".into(),
                7 => x.outputs.3[0] = "Off".into(),
                8 => x.edid.clear(),
                _ => x.outputs.2[2] = "1".into(),
            }
            assert!(refused(&x, 10, sig).is_none());
        }
    }
    #[test]
    fn require_fresh_matching_pair() {
        let text="[  123.010005] alsa_decoder_codec 1910: codec 51 (DTS_HD) is not suppported\n[  123.010006] alsa_decoder_start 2223: audio decoder codec is not setted, index 1 .";
        assert!(rejection(text, 123000000, 1, 51));
        assert!(!rejection(text, 123010005, 1, 51));
        assert!(!rejection(text, 123000000, 0, 51));
        assert!(!rejection(text, 123000000, 1, 48));
        assert!(!rejection(
            &text.replace("123.010006", "124.010006"),
            123000000,
            1,
            51
        ));
    }
    #[test]
    fn only_known_unmatched_mixer_state() {
        for code in [48, 51] {
            let mut info = [0; 22];
            assert!(allowed(Action::Select, &info, code, 0, 0, &[]));
            assert!(!allowed(Action::Start, &info, code, 0, 0, &[]));
            info[2] = code;
            assert!(allowed(Action::Start, &info, code, 0, 0, &[]));
            assert!(!allowed(Action::Select, &info, code, 0, 0, &[]));
            info[1] = 1;
            assert!(allowed(Action::Refresh, &info, code, 0, 0, &FALLBACK));
            for action in [Action::Start, Action::Refresh] {
                assert!(!allowed(action, &info, code, 0, 0, &[2, 1, 2, 0, 0]));
                assert!(!allowed(action, &info, code, 1, 0, &FALLBACK));
                assert!(!allowed(action, &info, code, 0, 1, &FALLBACK));
                assert!(!allowed(action, &info, 21, 0, 0, &FALLBACK));
            }
        }
    }
}
