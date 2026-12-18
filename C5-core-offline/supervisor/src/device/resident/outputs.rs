//! Output selection and observation for a single resident driver lifetime.
//! The fixture changes the sound menu. The same observation and EDID
//! checks also run when LG announces an externally initiated change.
use super::*;
use crate::device::{optical as opt, optical_profile as profiles};
use std::time::Duration;

fn pair(f: &Frame, port: usize) -> bool {
    profiles::limited(port, &f.edid) && profiles::limited(1, &f.input1)
}
pub(super) fn rejoin(e: &mut Engine<'_>) -> Result<bool> {
    let mut updated = false;
    for p in [3, 1] {
        let held = edid(p)?;
        if profiles::limited(p, &held) {
            e.beat()?;
            profile::publish(e.base, p, &held, false, e.id)?;
            report(&json!({"restored_earc":p,"owner":e.id,"profile":edid(p)?}))?;
            updated = true;
        }
    }
    Ok(updated)
}
// A disconnected clock can leave the previous decoder and label latched.
// This only permits a new source request. Never treat this as playback.
fn can_open(hdmi: &[String; 6], stopped: bool) -> bool {
    hdmi[0] == "1"
        && ((stopped && hdmi[1] == "0")
            || (hdmi[3..] == ["0", "0", "0"]
                && matches!(
                    hdmi[2].as_str(),
                    "NO_AUDIO" | "PCM" | "UNKNOWN" | "DEFAULT" | "DTS" | "DTS_HD" | "DTS_HD_HRA"
                )))
}
pub(super) fn prepare(e: &mut Engine<'_>, mut extra: impl FnMut() -> Result<()>) -> Result<()> {
    let base = e.base;
    profiles::constrain(base, e.id, || {
        e.beat()?;
        extra()
    })
}
pub(super) fn slot(f: &Frame, p: usize) -> Result<usize> {
    let label = format!("HDMI_PORT{}", driver_index(p)?);
    let mut started = f.decoders.iter().enumerate().filter(|(_, d)| d[1] == "1");
    let (n, d) = started.next().ok_or("no active decoder")?;
    check(
        started.next().is_none() && d[0] == label && d[2] == "0" && d[5] == "1",
        "conflicting decoder",
    )?;
    Ok(n)
}
pub(super) fn optical_proof(
    e: &mut Engine<'_>,
    f: &Frame,
    port: usize,
    since: u64,
    count: u64,
) -> Result<u64> {
    check(
        f.owner == e.id
            && pair(f, port)
            && opt::isolated(f)
            && f.outputs.1[4] == "Pass-Through"
            && opt::input_owner(f, port, "DTS")
            && f.hdmi[2..4] == ["DTS", "48000"],
        "optical carrier mismatch",
    )?;
    let cb = opt::verify_core(&driver::log(since)?, (since, f.end), slot(f, port)?, 1)?;
    e.boundary_status(count)?;
    report(&json!({"format":"DTS","optical_callback":cb,"count":count,"owner":e.id}))?;
    Ok(cb)
}

// LG can reroute the final frames of the old stream and emit PCM a few
// milliseconds later. Only the *first* callback following the acceptance
// can prove the crossing. This cannot establish a lock for the next clip.
fn crossing(lines: &[String], start: u64, end: u64, decoder: usize, optical: bool) -> Result<u64> {
    let mut accept = None;
    let mut cb = None;
    for line in lines {
        let Some(t) = crate::output::stamp(line) else {
            continue;
        };
        if t <= start || t > end {
            continue;
        }
        if line.contains("hd status codec=") && line.ends_with(": accepted") {
            check(
                accept.is_none() && t - start < 2_000_000,
                "multiple or stale switch events",
            )?;
            accept = Some(t);
        }
        if accept.is_some() && cb.is_none() && line.contains("_cb_output_status") {
            cb = Some(t)
        }
    }
    let stop = cb.ok_or("no switch callback")?;
    if optical {
        opt::verify_core(lines, (start, stop), decoder, 1)
    } else {
        crate::output::verify(lines, start, stop, "DTS", decoder, true)
    }
}
pub(super) fn consume_crossing(
    e: &mut Engine<'_>,
    start: u64,
    decoder: usize,
    optical: bool,
    count: u64,
) -> Result<()> {
    // LG pulses the source link during a profile change. No publication
    // or new stream is allowed until both physical links have settled.
    let until = now() + 1_300_000;
    loop {
        let levels = pins()?;
        if levels == [1, 1] {
            break;
        }
        check(
            levels == [0, 1] && now() < until,
            "source lost during handover",
        )?;
        e.beat()?;
        sleep(70);
    }
    check(
        owner()? == e.id
            && pins()? == [1, 1]
            && menu()? == if optical { opt::OPTICAL } else { ORDINARY },
        "handover scope",
    )?;
    let lines = driver::log(start)?;
    let proof = crossing(&lines, start, now(), decoder, optical);
    if proof.is_err() {
        report(&json!({"crossing_error":proof.err(),"log":lines}))?;
    }
    let cb = proof?;
    e.boundary_status(count)?;
    report(&json!({"in_flight":cb,"to_optical":optical,"count":count,"owner":e.id}))?;
    Ok(())
}

// The separate menu guard remains armed even if the workstation goes away.
struct Test<'a, 'b> {
    e: &'a mut Engine<'b>,
    rx: &'a Receiver<String>,
    guard: &'a mut guard::Guard,
    count: u64,
    changed: u64,
    stopped_optical: bool,
    closing_slot: Option<usize>,
}
impl Test<'_, '_> {
    fn beat(&mut self) -> Result<()> {
        check(now() - self.e.start < 86_000_000, "test budget")?;
        self.e.beat()?;
        self.guard.send("tick")
    }
    fn idle(&mut self, optical: bool) -> Result<crate::Stats> {
        let mut since = None;
        let start = now();
        let mut starts = None;
        let mut last = 0;
        let mut matched = None;
        let mut prior_uf = None;
        loop {
            self.beat()?;
            let f = Frame::read(3)?;
            let c = self.e.stats()?;
            check(
                c["hd_status_accepts"] == self.count && f.owner == self.e.id,
                "unexpected idle callback",
            )?;
            if f.end - start > 9_000_000 {
                report(
                    &json!({"idle_failed":optical,"stats":c,"frame":f,"menu":menu()?,"ports":ports()?}),
                )?;
                return Err("idle input unavailable");
            }
            if starts != Some(c["input_starts"]) || matched != Some(c["calls_matched"]) {
                matched = Some(c["calls_matched"]);
                starts = Some(c["input_starts"]);
                since = None;
                report(&json!({"idle_start":starts,"age_us":f.end-start}))?;
            }
            let ok = if optical {
                opt::isolated(&f) && pair(&f, 3)
            } else {
                f.output(true) && f.edid == profile::NEW3
            };
            // LG can also leave *all* the HDMI fields latched after ALSA
            // closes. Only the exact source we closed can use this retry.
            let uf = opt::read_counter(&f)?;
            let starved = optical
                && self.stopped_optical
                && f.hdmi[..4] == ["1", "1", "DTS", "48000"]
                && prior_uf.is_some_and(|prior| uf > prior);
            prior_uf = Some(uf);
            if ok && (starved || can_open(&f.hdmi, f.decoders.iter().all(|d| d[1] == "0"))) {
                let t = *since.get_or_insert(f.end);
                if f.end - t > 760_000 {
                    let r = Route::read()?;
                    check(
                        r.port == "3"
                            && r.pins == [1, 1]
                            && r.menu == if optical { opt::OPTICAL } else { ORDINARY }
                            && c["input_starts"] == counters()?["input_starts"]
                            && c["hd_status_accepts"] == self.count,
                        "input changed before playback",
                    )?;
                    report(
                        &json!({"idle":true,"starved":starved,"optical":optical,"baseline":starts,"frame":f,"stats":c}),
                    )?;
                    return Ok(c);
                }
            } else {
                since = None
            }
            if f.end - last > 1_500_000 {
                last = f.end;
                report(&json!({"awaiting_idle":f.hdmi[2],"frame":f,"stats":c}))?
            }
            sleep(125)
        }
    }
    fn change(&mut self, to_optical: bool) -> Result<()> {
        self.beat()?;
        self.changed = now();
        opt::select(to_optical)?;
        report(&json!({"requested_optical":to_optical,"owner":self.e.id,"since":self.changed}))
    }
    fn settle(&mut self, to_optical: bool) -> Result<()> {
        let mut ok = None;
        loop {
            self.beat()?;
            let f = Frame::read(3)?;
            let c = self.e.stats()?;
            if c["hd_status_accepts"] == self.count + 1 {
                let slot = self.closing_slot.take().ok_or("unarmed handover")?;
                consume_crossing(self.e, self.changed, slot, to_optical, self.count + 1)?;
                self.count += 1;
            }
            check(
                f.owner == self.e.id && c["hd_status_accepts"] == self.count,
                "unexpected handover event",
            )?;
            let hardware = if to_optical {
                opt::isolated(&f)
            } else {
                f.output(true)
            };
            if hardware && menu()? == if to_optical { opt::OPTICAL } else { ORDINARY } {
                if f.end - *ok.get_or_insert(f.end) > 750_000 {
                    break;
                }
            } else {
                ok = None
            }
            if now() - self.changed > 12_000_000 {
                report(&json!({"route_timeout":true,"frame":f,"menu":menu()?,"ports":ports()?}))?;
                return Err("output did not settle");
            }
            sleep(150);
        }
        self.closing_slot = None;
        report(
            &json!({"hardware_optical":to_optical,"after_us":now()-self.changed,"ports":ports()?,"controls":controls()?}),
        )?;
        if to_optical {
            prepare(self.e, || self.guard.send("tick"))?;
        } else {
            let mut stable = None;
            loop {
                self.beat()?;
                let f = Frame::read(3)?;
                if f.output(true)
                    && receiver().is_ok_and(|v| v.0)
                    && (matches!(f.edid.as_str(), STOCK3 | profile::NEW3)
                        || profiles::limited(3, &f.edid))
                {
                    if f.end - *stable.get_or_insert(f.end) > 650_000 {
                        if f.edid == STOCK3 {
                            profile::publish(self.e.base, 3, STOCK3, false, self.e.id)?;
                        }
                        rejoin(self.e)?;
                        break;
                    }
                } else {
                    stable = None
                }
                check(now() - self.changed < 16_000_000, "missing eARC EDID")?;
                sleep(145)
            }
        }
        report(
            &json!({"profiles_settled":true,"ports":ports()?,"owner":self.e.id,"elapsed":now()-self.changed}),
        )
    }
    fn stop(&mut self) -> Result<()> {
        report(&json!({"request":"stop"}))?;
        let end = now() + 4_200_000;
        while now() < end {
            let s = self
                .rx
                .recv_timeout(Duration::from_millis(3500))
                .map_err(|_| "source release timeout")?;
            if s == "stopped" {
                return self.beat();
            }
            check(s == "tick", "unexpected release message")?;
        }
        Err("no source release")
    }
    fn play(&mut self, optical: bool, hd: bool, handover: bool) -> Result<()> {
        check(
            !hd || (!optical && !handover),
            "only core may cross Optical",
        )?;
        let baseline = self.idle(optical)?;
        self.stopped_optical = false;
        let route = if optical { "optical" } else { "earc" };
        let target = edid(3)?;
        let codec = if hd { "DTS_HD" } else { "DTS" };
        let start = now();
        check(
            if optical {
                profiles::limited(3, &target)
            } else {
                target == profile::NEW3
            },
            "source profile changed",
        )?;
        report(
            &json!({"request":"source","route":route,"codec":codec,"target":target,"other":edid(1)?,"owner":self.e.id}),
        )?;
        check(
            self.rx.recv_timeout(Duration::from_millis(5900)).as_deref() == Ok(codec),
            "missing source",
        )?;
        let mut host = now();
        let mut steady = None;
        let mut prev = None;
        let result = (|| {
            while now() - start < 14_500_000 {
                self.beat()?;
                check(
                    poll_source(self.rx, &mut host)? && now() - host < 1_800_000,
                    "source absent",
                )?;
                let f = Frame::read(3)?;
                let s = self.e.stats()?;
                let n = s["hd_status_accepts"];
                let starts = s["input_starts"];
                if prev != Some((starts, n)) {
                    report(
                        &json!({"playing":route,"starts":starts,"count":n,"frame":f,"stats":s}),
                    )?;
                    prev = Some((starts, n));
                }
                check(
                    n >= self.count
                        && n <= self.count + 1
                        && starts <= baseline["input_starts"] + 2
                        && s["calls_matched"] <= baseline["calls_matched"] + 8
                        && s["mute_fixes"] <= baseline["mute_fixes"] + 10,
                    "unexpected stream counter",
                )?;
                check(
                    f.owner == self.e.id
                        && f.edid == target
                        && if optical {
                            pair(&f, 3)
                                && opt::isolated(&f)
                                && s["hd_name_fixes"] == baseline["hd_name_fixes"]
                        } else {
                            f.output(true)
                        },
                    "route changed during test",
                )?;
                check(
                    !f.clocked()
                        || f.hdmi[2] == codec
                        || (n == self.count
                            && now() - start < 5_000_000
                            && matches!(
                                f.hdmi[2].as_str(),
                                "UNKNOWN" | "DEFAULT" | "NO_AUDIO" | "PCM"
                            )),
                    "unexpected input format",
                )?;
                let active = if optical {
                    opt::input_owner(&f, 3, "DTS") && f.outputs.1[4] == "Pass-Through"
                } else {
                    f.clocked()
                        && f.hdmi[2] == codec
                        && f.hdmi[3] == if hd { "192000" } else { "48000" }
                        && f.outputs.2[3] == "Pass-Through"
                        && slot(&f, 3).is_ok()
                };
                if n == self.count + 1 && active && s["calls_matched"] > baseline["calls_matched"] {
                    let u = if optical {
                        opt::read_counter(&f)?
                    } else {
                        f.underflow()?
                    };
                    let (t, old, k, initial) =
                        *steady.get_or_insert((f.end, u, slot(&f, 3)?, starts));
                    check(
                        k == slot(&f, 3)? && initial == starts,
                        "decoder restarted after lock",
                    )?;
                    if u != old {
                        check(f.end - t < 800_000, "stream underflow")?;
                        steady = None
                    } else if f.end - t >= 3_300_000 {
                        let r = Route::read()?;
                        check(
                            r.menu == if optical { opt::OPTICAL } else { ORDINARY }
                                && r.port == "3"
                                && r.pins == [1, 1],
                            "menu changed",
                        )?;
                        let cb = if optical {
                            optical_proof(self.e, &f, 3, start, n)?
                        } else {
                            verify_status(self.e, &r, &f, n, start)?
                        };
                        check(cb > start && cb <= f.end, "no fresh status")?;
                        self.count = n;
                        report(
                            &json!({"verified":route,"codec":codec,"steady_us":f.end-t,"callback":cb,"underflow":u,
                            "owner":f.owner,"stats":s,"frame":f,"starts_after_request":starts-baseline["input_starts"]}),
                        )?;
                        if handover {
                            self.closing_slot = Some(k);
                            report(&json!({"changing":true}))?;
                            self.change(!optical)?;
                        }
                        return Ok(());
                    }
                } else {
                    check(steady.is_none(), "carrier dropped after acceptance")?
                }
                sleep(95)
            }
            Err("no stable DTS output")
        })();
        let stopped = self.stop();
        if result.is_err() {
            report(
                &json!({"source_error":result.err(),"frame":Frame::read(3)?,"log":driver::log(start)?,"stats":counters()?}),
            )?;
        }
        stopped?;
        self.stopped_optical = result.is_ok() && optical && !handover;
        result
    }
}

pub(in crate::device) fn exercise(
    e: &mut Engine<'_>,
    rx: &Receiver<String>,
    playing: bool,
) -> Result<()> {
    let previous = guard::sound_history()?;
    let mut g = guard::armed_guard("--c5-optical-route-guard")?;
    let result = (|| {
        let mut t = Test {
            e,
            rx,
            guard: &mut g,
            count: 0,
            changed: 0,
            stopped_optical: false,
            closing_slot: None,
        };
        report(&json!({"resident":true,"owner":t.e.id,"live_switch":playing}))?;
        profile::launch(3)?;
        t.play(false, !playing, playing)?;
        if !playing {
            t.change(true)?
        }
        t.settle(true)?;
        t.play(true, false, false)?;
        // The second opening has to acquire a new callback with the same driver.
        t.play(true, false, playing)?;
        if !playing {
            t.change(false)?
        }
        t.settle(false)?;
        t.play(false, !playing, false)?;
        t.e.event("close", json!({}))?;
        Ok(())
    })();
    if result.is_err() {
        let _ = report(
            &json!({"exercise_error":result.err(),"ports":ports().ok(),"frame":Frame::read(3).ok(),"stats":counters().ok(),"controls":controls().ok()}),
        );
    }
    let _ = e.beat();
    let done = g.finish("restored");
    e.beat()?;
    done?;
    check(opt::history()? == previous, "sound selection history")?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn last_core_frames_may_precede_pcm_but_never_prove_a_restart() {
        let mut l=[
            "[1.000033] hd status codec=5 output-type=2 matched=0 adec0-codec=48 started=1 adec1-codec=1 started=0 decoder=0: accepted",
            "[1.000063] _cb_output_status 706: OPTIC ??? 2 ch 2 acmod 48000 Hz.",
            "[1.072100] _cb_output_status 706: OPTIC pcm 2 ch 2 acmod 48000 Hz."
        ].map(str::to_string).to_vec();
        assert_eq!(crossing(&l, 1_000_000, 1_080_000, 0, true), Ok(1_000_063));
        assert!(crossing(&l, 1_000_000, 1_080_000, 1, true).is_err());
        assert!(crossing(&l, 1_000_000, 1_080_000, 0, false).is_err());
        assert!(crossing(&l, 1_000_064, 1_080_000, 0, true).is_err());
        assert!(opt::verify_core(&l, (1_000_000, 1_080_000), 0, 1).is_err());
        l.push(l[0].clone());
        assert!(crossing(&l, 1_000_000, 1_080_000, 0, true).is_err());
    }
    #[test]
    fn stale_label_needs_all_clocks_gone() {
        let h = ["1", "1", "DTS", "0", "0", "0"].map(str::to_string);
        assert!(can_open(&h, false));
        for i in 3..6 {
            let mut x = h.clone();
            x[i] = "48000".into();
            assert!(!can_open(&x, false));
        }
        let off = ["0", "0", "DTS", "0", "0", "0"].map(str::to_string);
        assert!(!can_open(&off, true));
    }
}
