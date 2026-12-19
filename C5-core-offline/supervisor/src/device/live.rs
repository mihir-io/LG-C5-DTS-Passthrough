//! The active source and the independent safety checks share no blocking
//! reads. Only this controller can authorize driver heartbeats.
use super::*;
use crate::{Event, Input, Mode, Session, Stats};
use std::sync::mpsc::{Receiver, TryRecvError};
use std::sync::{
    atomic::{AtomicBool, Ordering},
    Arc,
};
use std::thread::{self, JoinHandle};

pub(super) fn scoped(last: &Stats, c: &Stats, hd: bool) -> Result<()> {
    check_deltas(last, c, hd, false)
}
fn check_deltas(last: &Stats, c: &Stats, hd: bool, transition: bool) -> Result<()> {
    for (k, v) in [
        ("mode", 7),
        ("gate_open", 1),
        ("gate_opened_by_us", 1),
        ("selftest_passed", 1),
        ("probe_registered", 1),
        ("input_probes_registered", 2),
        ("hd_probes_registered", 2),
        ("mute_registered", 1),
        ("app_route", 0),
        ("app_overrides", 0),
        ("mix_clears", 0),
        ("format_changes", 0),
    ] {
        check(c.get(k) == Some(&v), "driver scope")?;
    }
    for (k, limit) in [
        ("input_starts", 1),
        ("calls_matched", if hd && transition { 8 } else { 5 }),
        ("mute_fixes", 8),
        ("hd_status_accepts", 1),
        ("hd_name_fixes", u64::from(hd)),
    ] {
        let new = c.get(k).ok_or("missing counter")?;
        let old = last.get(k).copied().unwrap_or_default();
        check(*new >= old && new - old <= limit, "counter change")?;
    }
    check(
        c["hd_name_fixes"] <= c["hd_status_accepts"],
        "HD label count",
    )
}
#[derive(Clone, Copy)]
struct CoreSample {
    at: u64,
    accepts: u64,
    starts: u64,
    optical: bool,
}
impl CoreSample {
    fn changing(self, end: u64, active: bool, accepts: u64, starts: u64) -> bool {
        !active
            && end.checked_sub(self.at).is_some_and(|age| age < 1_500_000)
            && self.accepts > 0
            && self.accepts == accepts
            && self.starts == starts
    }
}

struct Sampler {
    stop: Arc<AtomicBool>,
    worker: Option<JoinHandle<Result<usize>>>,
    arc_rows: Receiver<(u64, Stats)>,
}
impl Sampler {
    fn start(id: u64, hd: bool) -> Result<Self> {
        let stop = Arc::new(AtomicBool::new(false));
        let done = stop.clone();
        // Preserve order while the main controller waits on LG. A stalled
        // reader cannot block sampling or silently discard an event.
        let (tx, arc_rows) = std::sync::mpsc::sync_channel(384);
        let worker = thread::Builder::new()
            .stack_size(384 * 1024)
            .spawn(move || {
                let mut last = counters()?;
                let mut n = 0;
                let mut outage = None;
                let mut core:Option<CoreSample> = None;
                let mut crossing = None;
                while !done.load(Ordering::Acquire) {
                    let c = counters()?;
                    check(owner()? == id, "sampler ownership")?;
                    let frame = Frame::read(3)?;
                    // A measured core handover can issue seven routing
                    // matches in one sample. Keep the 12-match outage cap
                    // and all acceptance, decoder, mute and time limits.
                    let switching=core.is_some_and(|s|s.changing(frame.end,
                        if s.optical { optical::isolated(&frame) } else { frame.output(true) },
                        last["hd_status_accepts"],c["input_starts"]));
                    if let Err(error)=check_deltas(&last,&c,hd,switching){
                        report(&json!({"sample_error":error,"switching":switching,"last":last,"stats":c,"frame":frame}))?;
                        return Err(error)
                    }
                    if !hd {
                        tx.try_send((now(), c.clone()))
                            .map_err(|_| "ARC sampler backlog")?;
                    }
                    let optic =
                        optical::isolated(&frame) && optical_profile::limited(3, &frame.edid);
                    if hd && !frame.output(true) && !optic {
                        let (start, base) = outage.get_or_insert_with(|| (now(), last.clone()));
                        check(now() - *start < 16_000_000, "output transition deadline")?;
                        for (name, max) in [
                            ("input_starts", 3),
                            ("calls_matched", 12),
                            ("mute_fixes", 9),
                            ("hd_status_accepts", 1),
                        ] {
                            check(
                                c[name] >= base[name] && c[name] - base[name] <= max,
                                "output activity limit",
                            )?
                        }
                        if c["hd_status_accepts"] > base["hd_status_accepts"] {
                            // A playing core stream may be routed to the other
                            // transmitter before LG replaces the EDID. Permit
                            // one candidate from that decoder. The controller
                            // must still verify the exact callback in the log.
                            let levels=pins()?;
                            if core.is_some_and(|s| {
                                s.changing(frame.end,false,base["hd_status_accepts"],c["input_starts"])
                            }) && levels[1]==1
                            {
                                if crossing.is_none(){
                                    report(&json!({"early_core":c["hd_status_accepts"],"pins":levels,"frame":frame}))?;
                                }
                                crossing = Some(c["hd_status_accepts"]);
                            }
                            let expected = (crossing == Some(c["hd_status_accepts"]) && levels[1]==1)
                                    || (frame.clocked()
                                        && frame.edid == profile::NEW3
                                        && frame.outputs.2[..3] == ["1", "1", "0"]
                                        && frame.outputs.1[..4] == ["0", "0", "0", "1"]
                                        && levels == [1, 1]);
                            if !expected {
                                report(&json!({"unexpected_switch":c,"pins":levels,"baseline":base,"frame":frame}))?;
                                return Err("unexpected status during diversion")
                            }
                        }
                    } else {
                        outage = None;
                        crossing = None;
                        if hd
                            && optical::input_owner(&frame, 3, "DTS")
                            && ((optic && frame.outputs.1[4] == "Pass-Through")
                                || (frame.output(true) && frame.outputs.2[3] == "Pass-Through"))
                        {
                            core = Some(CoreSample{at:frame.end,accepts:c["hd_status_accepts"],starts:c["input_starts"],optical:optic});
                        }
                    }
                    last = c;
                    n += 1;
                    sleep(26)
                }
                Ok(n)
            })
            .map_err(|_| "fast sampler")?;
        Ok(Self {
            stop,
            worker: Some(worker),
            arc_rows,
        })
    }
    fn healthy(&self) -> Result<()> {
        check(
            self.worker.as_ref().is_some_and(|w| !w.is_finished()),
            "fast sampler stopped",
        )
    }
    fn finish(mut self) -> Result<usize> {
        self.stop.store(true, Ordering::Release);
        self.worker
            .take()
            .ok_or("sampler")?
            .join()
            .map_err(|_| "sampler exit")?
    }
}
impl Drop for Sampler {
    fn drop(&mut self) {
        self.stop.store(true, Ordering::Release)
    }
}
pub(super) struct Engine<'a> {
    pub base: &'a Snapshot,
    pub id: u64,
    pub start: u64,
    policy: Option<Session>,
    profile: &'a mut guard::Guard,
    driver: &'a mut guard::Guard,
    sampler: Sampler,
    beats: u64,
}
impl Engine<'_> {
    pub(super) fn boundary_status(&mut self, count: u64) -> Result<()> {
        let session = self.policy.as_mut().ok_or("missing resident policy")?;
        check(
            session.counts[1] == count && self.base.enhanced,
            "output switch count",
        )?;
        session.e.boundary(count)
    }
    pub fn event(&mut self, op: &str, mut data: Value) -> Result<Value> {
        self.sampler.healthy()?;
        data["at"] = json!(now());
        data["owner"] = json!(self.id);
        data["op"] = json!(op);
        let request: Input = serde_json::from_value(data).map_err(|_| "local event format")?;
        crate::dispatch(&mut self.policy, request)
    }
    pub fn stats(&mut self) -> Result<Stats> {
        check(owner()? == self.id, "session owner")?;
        if self.base.enhanced {
            return self.accept_stats(counters()?);
        }
        let mut item = self
            .sampler
            .arc_rows
            .recv_timeout(Duration::from_millis(240))
            .map_err(|_| "no ARC counter sample")?;
        loop {
            let (at, row) = item;
            let stats = self.accept_stats(row)?;
            match self.sampler.arc_rows.try_recv() {
                Ok(next) => item = next,
                Err(TryRecvError::Empty) => {
                    check(now() - at < 220_000, "stale ARC counters")?;
                    return Ok(stats);
                }
                Err(TryRecvError::Disconnected) => return Err("ARC sampler ended"),
            }
        }
    }
    fn accept_stats(&mut self, stats: Stats) -> Result<Stats> {
        if !self.base.enhanced
            && self.policy.as_ref().is_some_and(|s| {
                s.counts[..2] != [stats["input_starts"], stats["hd_status_accepts"]]
            })
        {
            report(
                &json!({"starts":stats["input_starts"],"accepts":stats["hd_status_accepts"],"elapsed":now()-self.start,"matches":stats["calls_matched"],"fixes":stats["mute_fixes"]}),
            )?;
        }
        crate::dispatch(
            &mut self.policy,
            Input {
                at: now(),
                owner: self.id,
                event: Event::Stats {
                    stats: stats.clone(),
                },
            },
        )?;
        Ok(stats)
    }
    pub fn beat(&mut self) -> Result<()> {
        self.sampler.healthy()?;
        if now() - self.beats > 420_000 {
            self.profile.send("tick")?;
            self.driver.send("tick")?;
            self.beats = now();
        }
        Ok(())
    }
    fn arc_link(&self) -> Result<Value> {
        let s = Snapshot::read()?;
        check(
            !s.enhanced
                && s.model == profile::TRIAL
                && s.db == [DB, profile::CHANGED]
                && s.owner == self.id
                && s.services == self.base.services
                && s.cache == self.base.cache
                && s.menu == ORDINARY,
            "ARC link state",
        )?;
        let f = Frame::read(3)?;
        let sim = luna(
            "menu",
            json!({"category":"other","keys":["simplinkEnable"]}),
        )?;
        Ok(
            json!({"links":s.ports,"activation":s.receiver["activation"],"receiver":s.receiver["templates"][0],
 "profile":s.receiver["profile"],"device":"arc","model":s.model,
 "menu":[s.menu[0],s.menu[1],s.menu[2],s.menu[3],sim["settings"]["simplinkEnable"]],
 "arc_on":f.arc_on,"earc":f.outputs.3[0],"output":f.outputs.2[..3],"optical":f.outputs.1[..3],
 "capabilities":s.receiver["capabilities"],"receiver_port":s.receiver["port"]}),
        )
    }
    pub fn restrict(&mut self, prime: bool) -> Result<()> {
        if prime {
            profile::launch(3)?;
            sleep(1650);
            let pre = Snapshot::read()?;
            check(
                pre.ports[2] == crate::arc::WIDE[2] && pre.owner == self.id && pre.front == "3",
                "ARC proposal",
            )?;
            profile::launch(1)?;
            sleep(1350);
        }
        self.stats()?;
        let link = self.arc_link()?;
        let plan = self.event("plan", json!({"link":link}))?;
        check(
            plan["action"] == "restrict" && plan["block"] == "290957071507503d04c0",
            "no core limit",
        )?;
        let mut last_publish = None;
        for p in plan["ports"].as_array().ok_or("plan ports")? {
            let port = p.as_u64().ok_or("port")? as usize;
            check(matches!(port, 1 | 3), "non-source port")?;
            last_publish = Some(profile::publish(
                self.base,
                port,
                link["links"][port - 1].as_str().ok_or("EDID")?,
                false,
                self.id,
            )?);
            self.beat()?;
        }
        if prime {
            profile::launch(3)?;
            let since = last_publish.ok_or("initial ARC setup")?;
            sleep((since + 2_850_000).saturating_sub(now()).div_ceil(1000));
        } else if let Some(at) = last_publish {
            // Cable observation is part of the original 2.1 s settling
            // interval after the write. Never extend the driver's lease.
            let left = (at + 2_100_000).saturating_sub(now());
            sleep(left.div_ceil(1000));
        }
        let next = self.arc_link()?;
        self.stats()?;
        check(
            self.event("readback", json!({"link":next}))?["action"] == "listen",
            "ARC source return",
        )?;
        self.beat()
    }
    fn source(&mut self, rx: &Receiver<String>) -> Result<String> {
        report(&json!({"request":"source","enhanced":self.base.enhanced,"owner":self.id}))?;
        let msg = rx
            .recv_timeout(Duration::from_millis(7300))
            .map_err(|_| "source deadline")?;
        check(
            msg == "DTS" || (self.base.enhanced && msg == "DTS_HD"),
            "source format",
        )?;
        self.beat()?;
        Ok(msg)
    }
    fn play(
        &mut self,
        rx: &Receiver<String>,
        codec: &str,
        from: u64,
        expected_count: u64,
    ) -> Result<()> {
        let hd = self.base.enhanced;
        let mut source = now();
        let mut next = 0;
        let mut prior = source;
        let mut locked: Option<(u64, u64)> = None;
        let mut samples = 0;
        let hz = if codec == "DTS_HD" { "192000" } else { "48000" };
        while now() - source < 3_500_000 && now() - from < 14_000_000 {
            match rx.try_recv() {
                Ok(s) if s == "tick" => source = now(),
                Err(TryRecvError::Empty) => (),
                _ => return Err("source closed"),
            }
            if now() > next {
                let read = now();
                let m = menu()?;
                check(
                    m == ORDINARY && foreground()? == "3" && pins()? == [1, 1],
                    "input or output changed",
                )?;
                if hd {
                    self.event(
                        "menu",
                        json!({"since":prior,"issued":read,"reply":now(),"retried":false}),
                    )?;
                }
                prior = now();
                next = prior + 630_000;
            }
            let count = self.stats()?["hd_status_accepts"];
            let f = Frame::read(3)?;
            check(
                f.owner == self.id && count <= expected_count,
                "unexpected source lifecycle",
            )?;
            let action = if hd {
                check(f.edid == profile::NEW3, "eARC source EDID")?;
                let ans = self.event(
                    "route",
                    json!({"route":f.route("3",&self.base.menu,pins()?,count)?}),
                )?;
                check(ans["renew"] == true, "inactive eARC")?;
                ans
            } else {
                self.event("frame", json!({"frame":f}))?
            };
            let expected = if !hd {
                "stable"
            } else if codec == "DTS" {
                "core"
            } else {
                "hd"
            };
            if action["action"] == expected
                && count == expected_count
                && f.hdmi[2] == codec
                && f.hdmi[3] == hz
                && f.output(hd)
                && f.outputs.2[3] == "Pass-Through"
            {
                let uf = f.underflow()?;
                let (since, _) = *locked.get_or_insert((now(), uf));
                if locked != Some((since, uf)) {
                    locked = Some((now(), uf));
                    samples = 0;
                } else {
                    samples += 1;
                    if (now() - since > 3_400_000 && samples >= 15) || !hd {
                        let logs = driver::log(from)?;
                        let verified = if hd {
                            let slot = f
                                .decoders
                                .iter()
                                .position(|d| {
                                    d[1] == "1"
                                        && d[0] == "HDMI_PORT1"
                                        && d[2] == "0"
                                        && d[5] == "1"
                                })
                                .ok_or("active HDMI decoder")?;
                            self.event(
                                "proof",
                                json!({"start":from,"codec":codec,"slot":slot,"log":logs}),
                            )?
                        } else {
                            self.event("verify", json!({"log":logs}))?
                        };
                        check(
                            verified["action"] == "verified" && verified["codec"] == codec,
                            "output evidence",
                        )?;
                        let cb = verified["callback"].as_u64().ok_or("output clock")?;
                        let (steady, end) = if hd {
                            (since.max(cb), f.end)
                        } else {
                            self.policy.as_ref().ok_or("ARC session")?.a.interval()?
                        };
                        check(
                            end >= steady && end - steady >= if hd { 2_300_000 } else { 1_600_000 },
                            "carrier too short",
                        )?;
                        return report(
                            &json!({"verified":codec,"hz":hz,"owner":self.id,"count":count,"start":from,"callback":cb,
 "since":steady,"steady_us":end-steady,"samples":samples,"underflow":uf}),
                        );
                    }
                }
            } else {
                locked = None;
                samples = 0;
            }
            self.beat()?;
            sleep(85);
        }
        Err("signal not verified before deadline")
    }
    fn arc_cycle(&mut self, rx: &Receiver<String>) -> Result<()> {
        let mut host = now();
        for p in [1u8, 3] {
            self.event("change", json!({"to":p}))?;
            let start = now();
            profile::launch(p)?;
            let mut since = None;
            loop {
                check(
                    now() - self.start < 30_500_000 && now() - start < 6_300_000,
                    "direct ARC window",
                )?;
                match rx.try_recv() {
                    Ok(x) if x == "tick" => host = now(),
                    Err(TryRecvError::Empty) => (),
                    _ => return Err("source stopped on ARC"),
                }
                check(now() - host < 3_500_000, "source timeout")?;
                let n = self.stats()?["hd_status_accepts"];
                let f = Frame::read(p as usize)?;
                let a = self.event("frame", json!({"frame":f}))?;
                self.beat()?;
                if a["action"] == "stable" {
                    let t = *since.get_or_insert(now());
                    if now() - t >= if p == 1 { 250_000 } else { 950_000 } {
                        let answer = self.event("verify", json!({"log":driver::log(start)?}))?;
                        check(answer["action"] == "verified", "ARC callback")?;
                        if p == 1 {
                            report(&json!({"away_pcm":true}))?;
                        } else {
                            let (begin, end) =
                                self.policy.as_ref().ok_or("ARC session")?.a.interval()?;
                            report(
                                &json!({"format":"DTS","callback":answer["callback"],"count":n,"owner":self.id}),
                            )?;
                            report(
                                &json!({"resumed":"DTS","count":n,"owner":self.id,"steady_us":end-begin,"underflow":f.underflow()?}),
                            )?;
                        }
                        break;
                    }
                }
                sleep(98)
            }
        }
        Ok(())
    }
    fn excursion(&mut self, leg: guard::Excursion) -> Result<()> {
        check(
            !self.base.enhanced
                && now() - self.start < 18_000_000
                && menu()? == ORDINARY
                && self.stats()?["hd_status_accepts"] == 1
                && foreground()? == "3",
            "ARC excursion window",
        )?;
        let old = guard::sound_history()?;
        self.event("change", json!({"to":0}))?;
        self.beat()?;
        let rollback = guard::armed_guard(leg.mode())?;
        let changed = now();
        let outward = (|| {
            leg.set(true)?;
            let mut seen = false;
            while now() - changed < 3_300_000 {
                let f = Frame::read(3)?;
                check(
                    self.event("frame", json!({"frame":f}))?["action"] == "suspend",
                    "ARC not suspended",
                )?;
                self.stats()?;
                self.beat()?;
                if !seen && now() - changed > 870_000 {
                    check(
                        menu()? == leg.away() && foreground()? == "3",
                        "ARC menu transition",
                    )?;
                    seen = true;
                    report(&json!({"excursion":leg.target(),"owner":self.id}))?;
                }
                sleep(115)
            }
            check(seen && menu()? == leg.away(), "ARC excursion missing")
        })();
        rollback.finish("restored")?;
        outward?;
        check(
            menu()? == ORDINARY && guard::sound_history()? == old,
            "ARC previous setting",
        )?;
        loop {
            check(
                now() - self.start < 24_900_000 && foreground()? == "3",
                "ARC handshake deadline",
            )?;
            self.stats()?;
            self.beat()?;
            let f = Frame::read(3)?;
            self.event("frame", json!({"frame":f}))?;
            if f.output(false)
                && receiver()
                    .is_ok_and(|(hd, r)| !hd && r["templates"][0] == "2c0957071507503d1ec05f7e07")
            {
                break;
            }
            sleep(215);
        }
        self.restrict(false)?;
        check(
            now() - self.start < 26_900_000 && menu()? == ORDINARY && foreground()? == "3",
            "ARC resume deadline",
        )?;
        report(&json!({"restored_menu":leg.target(),"owner":self.id}))
    }
    fn clip(&mut self, rx: &Receiver<String>, plan: Plan) -> Result<()> {
        let switch = plan == Plan::Switch;
        let toggle = plan == Plan::Toggle;
        if !self.base.enhanced {
            self.restrict(true)?;
        }
        let trip = if let Plan::Menu(leg) = plan {
            Some(leg)
        } else {
            None
        };
        self.stream(rx, switch, toggle, 1, trip)?;
        if trip.is_some() {
            self.stream(rx, false, false, 2, None)?;
        }
        self.event("close", json!({}))?;
        Ok(())
    }
    fn stream(
        &mut self,
        rx: &Receiver<String>,
        switch: bool,
        toggle: bool,
        count: u64,
        trip: Option<guard::Excursion>,
    ) -> Result<()> {
        let from = now();
        self.beat()?;
        let codec = self.source(rx)?;
        let result = (|| {
            if self.base.enhanced {
                profile::launch(3)?;
            }
            self.play(rx, &codec, from, count)?;
            if let Some(leg) = trip {
                // Leave the encoded stream running up to the real link loss.
                // The workstation closes the source when its EDID disappears.
                report(&json!({"link_change":leg.target()}))?;
                self.excursion(leg)?;
            }
            if switch && !self.base.enhanced {
                self.arc_cycle(rx)?;
            } else if switch || toggle {
                resident::monitor(self, rx, true, toggle)?;
            }
            Ok(())
        })();
        report(&json!({"request":"stop"}))?;
        let end = now() + 4_500_000;
        loop {
            check(now() < end, "source stop")?;
            let msg = rx
                .recv_timeout(Duration::from_millis(4000))
                .map_err(|_| "source stop deadline")?;
            if msg == "stopped" {
                break;
            }
            check(msg == "tick", "source stop response")?;
        }
        result?;
        self.beat()
    }
}
#[derive(PartialEq)]
enum Plan {
    Outputs(bool),
    Menu(guard::Excursion),
    Clip,
    Switch,
    Toggle,
    Resident,
    Independent,
}
pub(super) fn independent(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    check(base.enhanced, "requires eARC")?;
    run(base, id, start, p, d, Plan::Independent)
}
pub(super) fn menu_test(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
    leg: guard::Excursion,
) -> Result<()> {
    check(!base.enhanced, "requires direct ARC")?;
    run(base, id, start, p, d, Plan::Menu(leg))
}
pub(super) fn trial(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    run(base, id, start, p, d, Plan::Clip)
}
pub(super) fn switch(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    run(base, id, start, p, d, Plan::Switch)
}
pub(super) fn toggle(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    check(base.enhanced, "requires eARC")?;
    run(base, id, start, p, d, Plan::Toggle)
}
pub(super) fn watch(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    run(base, id, start, p, d, Plan::Resident)
}
pub(super) fn outputs(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
    playing: bool,
) -> Result<()> {
    check(base.enhanced, "eARC return required")?;
    run(base, id, start, p, d, Plan::Outputs(playing))
}
fn run(
    base: &Snapshot,
    id: u64,
    start: u64,
    profile: &mut guard::Guard,
    driver: &mut guard::Guard,
    plan: Plan,
) -> Result<()> {
    supervise(base, id, start, profile, driver, |engine| {
        if plan == Plan::Independent {
            return standalone::listen(engine);
        }
        let rx = guard::receive(std::io::stdin())?;
        if let Plan::Outputs(playing) = plan {
            resident::exercise(engine, &rx, playing)
        } else if plan == Plan::Resident {
            resident::monitor(engine, &rx, false, false)
        } else {
            engine.clip(&rx, plan)
        }
    })
}

// The late-start case enters the same session before its first mixer
// request. The sampler and both leases survive the handoff to playback.
pub(super) fn supervise(
    base: &Snapshot,
    id: u64,
    start: u64,
    profile: &mut guard::Guard,
    driver: &mut guard::Guard,
    work: impl FnOnce(&mut Engine<'_>) -> Result<()>,
) -> Result<()> {
    let sampler = Sampler::start(id, base.enhanced)?;
    let mut engine = Engine {
        base,
        id,
        start,
        policy: None,
        profile,
        driver,
        sampler,
        beats: 0,
    };
    let mode = if base.enhanced { Mode::Earc } else { Mode::Arc };
    crate::dispatch(
        &mut engine.policy,
        Input {
            at: now(),
            owner: id,
            event: Event::Open {
                mode,
                window: start,
            },
        },
    )?;
    engine.stats()?;
    let result = work(&mut engine);
    let counts = engine.sampler.finish();
    if result.is_err() || counts.is_err() {
        report(&json!({"stopped":result.err(),"sampler_error":counts.as_ref().err()}))?;
    }
    let count = counts?;
    report(&json!({"counter_samples":count,"session_us":now()-engine.start}))?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn routing_burst_requires_a_recent_core_handover() {
        let s = CoreSample {
            at: 2_000_000,
            accepts: 1,
            starts: 2,
            optical: false,
        };
        assert!(s.changing(2_267_000, false, 1, 2));
        assert!(!s.changing(2_267_000, true, 1, 2));
        assert!(!s.changing(2_267_000, false, 2, 2));
        assert!(!s.changing(2_267_000, false, 1, 3));
        assert!(!s.changing(3_500_000, false, 1, 2));
        let c: Stats = [
            ("mode", 7),
            ("gate_open", 1),
            ("gate_opened_by_us", 1),
            ("selftest_passed", 1),
            ("probe_registered", 1),
            ("input_probes_registered", 2),
            ("hd_probes_registered", 2),
            ("mute_registered", 1),
            ("app_route", 0),
            ("app_overrides", 0),
            ("mix_clears", 0),
            ("format_changes", 0),
            ("input_starts", 2),
            ("hd_status_accepts", 1),
            ("calls_matched", 8),
            ("mute_fixes", 4),
            ("hd_name_fixes", 0),
        ]
        .into_iter()
        .map(|(k, v)| (k.to_string(), v))
        .collect();
        let mut next = c.clone();
        next.insert("calls_matched".to_string(), 15);
        next.insert("hd_status_accepts".to_string(), 2);
        assert!(check_deltas(&c, &next, true, true).is_ok());
        assert!(scoped(&c, &next, true).is_err());
        assert!(check_deltas(&c, &next, false, true).is_err());
        next.insert("calls_matched".to_string(), 17);
        assert!(check_deltas(&c, &next, true, true).is_err());
        next.insert("calls_matched".to_string(), 15);
        next.insert("hd_status_accepts".to_string(), 3);
        assert!(check_deltas(&c, &next, true, true).is_err());
    }
}
