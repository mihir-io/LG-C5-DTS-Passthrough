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

fn scoped(last: &Stats, c: &Stats, hd: bool) -> Result<()> {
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
        ("calls_matched", 5),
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
struct Sampler {
    stop: Arc<AtomicBool>,
    worker: Option<JoinHandle<Result<usize>>>,
}
impl Sampler {
    fn start(id: u64, hd: bool) -> Result<Self> {
        let stop = Arc::new(AtomicBool::new(false));
        let done = stop.clone();
        let worker = thread::Builder::new()
            .stack_size(384 * 1024)
            .spawn(move || {
                let mut last = counters()?;
                let mut n = 0;
                let mut outage = None;
                while !done.load(Ordering::Acquire) {
                    let c = counters()?;
                    check(owner()? == id, "sampler ownership")?;
                    scoped(&last, &c, hd)?;
                    let frame = Frame::read(3)?;
                    if hd && !frame.output(true) {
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
                            check(
                                frame.clocked()
                                    && frame.edid == profile::NEW3
                                    && frame.outputs.2[..3] == ["1", "1", "0"]
                                    && frame.outputs.1[..4] == ["0", "0", "0", "1"]
                                    && pins()? == [1, 1],
                                "unexpected status during diversion",
                            )?;
                        }
                    } else {
                        outage = None;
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
        let stats = counters()?;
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
 "capabilities":s.receiver["capabilities"],"receiver_port":2}),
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
        for p in plan["ports"].as_array().ok_or("plan ports")? {
            let port = p.as_u64().ok_or("port")? as usize;
            check(matches!(port, 1 | 3), "non-source port")?;
            profile::publish(
                self.base,
                port,
                link["links"][port - 1].as_str().ok_or("EDID")?,
                false,
                self.id,
            )?;
            self.beat()?;
        }
        if prime {
            profile::launch(3)?
        }
        sleep(if prime { 2850 } else { 2100 });
        let next = self.arc_link()?;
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
    fn play(&mut self, rx: &Receiver<String>, codec: &str, from: u64) -> Result<()> {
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
                f.owner == self.id && count <= 1,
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
                && count == 1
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
                        let steady = if hd { since.max(cb) } else { cb };
                        check(now() - steady >= 2_300_000 || !hd, "carrier too short")?;
                        return report(
                            &json!({"verified":codec,"hz":hz,"owner":self.id,"count":count,"start":from,"callback":cb,
 "since":steady,"steady_us":now()-steady,"samples":samples,"underflow":uf}),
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
    fn clip(&mut self, rx: &Receiver<String>, switch: bool) -> Result<()> {
        if !self.base.enhanced {
            self.restrict(true)?;
        }
        let from = now();
        self.beat()?;
        let codec = self.source(rx)?;
        let result = (|| {
            if self.base.enhanced {
                profile::launch(3)?;
            }
            self.play(rx, &codec, from)?;
            if switch {
                resident::monitor(self, rx, true)?;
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
        self.beat()?;
        self.event("close", json!({}))?;
        Ok(())
    }
}
#[derive(PartialEq)]
enum Plan {
    Clip,
    Switch,
    Resident,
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
pub(super) fn watch(
    base: &Snapshot,
    id: u64,
    start: u64,
    p: &mut guard::Guard,
    d: &mut guard::Guard,
) -> Result<()> {
    run(base, id, start, p, d, Plan::Resident)
}
fn run(
    base: &Snapshot,
    id: u64,
    start: u64,
    profile: &mut guard::Guard,
    driver: &mut guard::Guard,
    plan: Plan,
) -> Result<()> {
    let rx = guard::receive(std::io::stdin())?;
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
    let result = if plan == Plan::Resident {
        resident::monitor(&mut engine, &rx, false)
    } else {
        engine.clip(&rx, plan == Plan::Switch)
    };
    let count = engine.sampler.finish()?;
    report(&json!({"counter_samples":count,"session_us":now()-engine.start}))?;
    result
}
