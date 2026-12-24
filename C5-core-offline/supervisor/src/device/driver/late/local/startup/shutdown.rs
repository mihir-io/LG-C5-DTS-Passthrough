//! Active Standby can leave the HDMI clock and format unchanged. Require
//! LG's completed power transition, stopped slots and muted outputs together.
use super::*;
use crate::device::launcher::{
    syslog,
    trace::{record, Event},
};

fn asleep(state: &Value) -> bool {
    state["state"] == "Active Standby" && state.get("processing").is_none()
}

fn quiet(f: &Frame, id: u64) -> bool {
    id != 0
        && f.owner == id
        && f.decoders.len() == 2
        && f.decoders.iter().any(|d| d[5] == "1")
        && f.decoders.iter().all(|d| {
            // A never-opened peer has no mute flag set. Require the
            // complete closed-slot signature, including no binding.
            d == &["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"]
                || (d[5] == "1"
                    && d[1] == "0"
                    && d[2] == "1"
                    && matches!(
                        d[0].as_str(),
                        "HDMI_PORT0" | "HDMI_PORT1" | "HDMI_PORT2" | "HDMI_PORT3"
                    ))
        })
        && f.outputs.1[..4] == ["0", "0", "0", "1"]
        && f.outputs.2[..3] == ["1", "1", "1"]
        && f.arc_on == "0"
        && f.outputs.3[0] == "On"
}

fn cached_standby(f: &Frame, id: u64, requests: &[String; 2]) -> Option<usize> {
    if id == 0 || f.owner != id || f.outputs.2 != ["1", "1", "1", "PCM", "1", "0"] {
        return None;
    }
    cached_slot(f, requests)
}

struct Sample {
    frame: Frame,
    cached: Option<[String; 2]>,
    counters: crate::Stats,
}

// Only compare *accepted* quiet samples. HDMI 1's EDID is an input
// advertisement, unrelated to decoder/output quiescence. Keep the reads
// and all other checks, including underflows and every live hook counter.
impl Sample {
    fn agrees(&self, next: &Self) -> bool {
        let (a, b) = (&self.frame, &next.frame);
        a.owner == b.owner
            && a.decoders == b.decoders
            && a.outputs == b.outputs
            && a.arc_on == b.arc_on
            && a.arc_fields == b.arc_fields
            && a.optic_fields == b.optic_fields
            && self.cached == next.cached
            && self.counters == next.counters
            && a.hdmi[..5] == b.hdmi[..5]
            && (a.hdmi[5] == b.hdmi[5] || adjacent_cts(&a.hdmi, &b.hdmi[5]))
    }
}

fn adjacent_cts(base: &[String; 6], next: &str) -> bool {
    let positive = |raw: &str| {
        raw.parse::<u32>()
            .ok()
            .filter(|n| *n > 0 && n.to_string() == raw)
    };
    base[0] == "1"
        && base[1] == "1"
        && positive(&base[3]).is_some()
        && positive(&base[4]).is_some()
        && matches!((positive(&base[5]),positive(next)), (Some(a),Some(b)) if a.abs_diff(b)==1)
}
fn sample(id: u64) -> std::result::Result<Sample, Option<Event>> {
    let missing = |_| Some(Event::StandbyRead);
    let power = luna("power", json!({})).map_err(missing)?;
    let phase = match power["state"].as_str() {
        Some("Active") => "active",
        Some("Active Standby") => "active_standby",
        Some("Suspend") => "suspend",
        Some("Power Off") => "off",
        _ => "other",
    };
    syslog::detail(
        "power",
        format_args!(
            "state={phase} processing={}",
            u8::from(power.get("processing").is_some())
        ),
    );
    if !asleep(&power) {
        let in_transition = power["state"] != "Active" || power.get("processing").is_some();
        return Err(in_transition.then_some(Event::StandbyPower));
    }
    // The decoder slots and outputs are shared by every input. Port one
    // supplies a consistent EDID sample, without selecting any source.
    let mut f = Frame::read(1).map_err(missing)?;
    #[cfg(feature = "boot-lab")]
    if !quiet(&f, id) {
        eprintln!(
            "standby waiting {} slots={:?} arc={:?} earc={:?} optical={:?}",
            now(),
            f.decoders,
            f.outputs.2,
            f.outputs.3,
            f.outputs.1
        );
    }
    let cached = if quiet(&f, id) {
        None
    } else {
        // LG mutes the hardware output separately from each decoder.
        // Re-read the complete source data on every sample, including
        // the final check immediately before release.
        let busy = |e| {
            syslog::reason("standby_wait", e);
            Some(Event::StandbyAudio)
        };
        let a = text("/proc/lgtv-driver/audio/adec.p0").map_err(missing)?;
        let b = text("/proc/lgtv-driver/audio/adec.p1").map_err(missing)?;
        let requests = checked_requests(&f, [&a, &b]).map_err(busy)?;
        let Some(slot) = cached_standby(&f, id, &requests) else {
            return Err(busy("decoder or output not quiescent"));
        };
        syslog::detail(
            "standby_cached",
            format_args!(
                "slot={slot} request={} peer_open={}",
                requests[slot],
                f.decoders[1 - slot][5]
            ),
        );
        Some(requests)
    };
    f.begin = 0;
    f.end = 0;
    f.outputs.0 = 0;
    Ok(Sample {
        frame: f,
        cached,
        counters: counters().map_err(missing)?,
    })
}

#[derive(Default)]
pub(super) struct Monitor {
    prior: Cell<Option<(u64, u64, Sample)>>,
    stable: Cell<bool>,
    last_event: Cell<Option<Event>>,
}
impl Monitor {
    // Repeated ticks do not fill the optional RAM history. Diagnostics
    // never enter the stability comparison or authorize rearming.
    fn note(&self, event: Option<Event>) {
        if self.last_event.replace(event) != event {
            if let Some(e) = event {
                record(e);
            }
        }
    }
    fn update(&self, t: u64, sample: Option<Sample>) -> bool {
        let previous = self.prior.take();
        self.stable.set(false);
        let Some(s) = sample else {
            return false;
        };
        // A long gap cannot count as evidence of quiet hardware.
        // Anchor the comparison to the FIRST sample, never to the preceding
        // tick. A ramp of one count per observation must not qualify.
        let (since, anchor) = match previous {
            Some((start, last, old))
                if old.agrees(&s) && t.checked_sub(last).is_some_and(|dt| dt <= 2_000_000) =>
            {
                (start, old)
            }
            Some((start, last, old)) => {
                let (a, b) = (&old.frame, &s.frame);
                syslog::detail("standby_restart",format_args!("quiet_ms={} gap_ms={} owner_change={} dec_change={} out_change={} uf_change={} counters_change={} clock_change={} cts_then={} cts_now={}",
                t.saturating_sub(start)/1000,t.saturating_sub(last)/1000,u8::from(a.owner!=b.owner),u8::from(a.decoders!=b.decoders),u8::from(a.outputs!=b.outputs||a.arc_on!=b.arc_on),u8::from(a.arc_fields!=b.arc_fields||a.optic_fields!=b.optic_fields),u8::from(old.counters!=s.counters),u8::from(a.hdmi!=b.hdmi),a.hdmi[5].parse::<u64>().unwrap_or(0),b.hdmi[5].parse::<u64>().unwrap_or(0)));
                let reason = if t.checked_sub(last).is_none_or(|dt| dt > 2_000_000) {
                    Event::StandbyGap
                } else if old.frame.hdmi[4..] != s.frame.hdmi[4..] {
                    Event::StandbyClock
                } else {
                    Event::StandbyChanged
                };
                self.note(Some(reason));
                (t, s)
            }
            None => {
                self.note(Some(Event::StandbySampling));
                (t, s)
            }
        };
        self.prior.set(Some((since, t, anchor)));
        self.stable.set(t.saturating_sub(since) >= 2_100_000);
        if self.ready() {
            self.note(Some(Event::StandbyReady));
            syslog::detail(
                "quiet_proof",
                format_args!("quiet_ms={}", t.saturating_sub(since) / 1000),
            );
        }
        self.ready()
    }
    pub(super) fn ready(&self) -> bool {
        self.stable.get()
    }
    pub(super) fn phase(&self) -> Option<Event> {
        self.last_event.get()
    }
    pub(super) fn observe(&self, id: u64) -> bool {
        let s = sample(id).inspect_err(|reason| self.note(*reason)).ok();
        self.update(standby::awake(), s)
    }
    pub(super) fn confirm(&self, id: u64) -> Result<()> {
        check(
            self.ready()
                && self.observe(id)
                && asleep(&luna("power", json!({}))?)
                && owner()? == id,
            "standby changed before release",
        )?;
        #[cfg(feature = "boot-lab")]
        eprintln!("standby quiet {} owner {id}", now());
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fixture() -> Sample {
        let mut counters = crate::Stats::new();
        counters.insert("calls_matched".into(), 1);
        Sample {
            counters,
            cached: None,
            frame: Frame {
                begin: 0,
                end: 0,
                owner: 73,
                hdmi: ["1", "1", "PCM", "48000", "5184", "468751"].map(str::to_owned),
                decoders: vec![
                    ["HDMI_PORT3", "0", "1", "UNKNOWN", "0", "1"].map(str::to_owned),
                    ["HDMI_PORT1", "0", "1", "UNKNOWN", "2", "1"].map(str::to_owned),
                ],
                outputs: (
                    0,
                    ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(str::to_owned),
                    ["1", "1", "1", "PCM", "1", "0"].map(str::to_owned),
                    ["On", "1", "0"].map(str::to_owned),
                ),
                arc_on: "0".into(),
                arc_fields: json!({"Underflow":"371"}),
                optic_fields: json!({}),
                input1: STOCK1.into(),
                edid: STOCK1.into(),
            },
        }
    }
    #[test]
    fn require_completed_standby_and_both_decoders_stopped_and_muted() {
        assert!(asleep(&json!({"state":"Active Standby"})));
        for s in [
            json!({"state":"Active"}),
            json!({"state":"Active Standby","processing":"Screen On"}),
            json!({"state":"Suspend"}),
            json!({}),
        ] {
            assert!(!asleep(&s));
        }
        let f = fixture().frame;
        assert!(quiet(&f, 73));
        assert!(!quiet(&f, 52));
        for peer in 0..=1 {
            let mut g = f.clone();
            g.decoders[peer] = ["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"].map(str::to_owned);
            assert!(quiet(&g, 73));
            for i in 0..6 {
                let mut changed = g.clone();
                changed.decoders[peer][i] = "invalid".into();
                assert!(!quiet(&changed, 73));
            }
            g.decoders[1 - peer] = g.decoders[peer].clone();
            assert!(!quiet(&g, 73));
        }
        for i in 0..2 {
            let mut g = f.clone();
            g.decoders[i][1] = "1".into();
            assert!(!quiet(&g, 73));
            g.decoders[i][1] = "0".into();
            g.decoders[i][2] = "0".into();
            assert!(!quiet(&g, 73));
        }
        let mut g = f.clone();
        g.outputs.2[2] = "0".into();
        assert!(!quiet(&g, 73));
        let mut g = f;
        g.outputs.1[0] = "1".into();
        assert!(!quiet(&g, 73));
    }
    #[test]
    fn stopped_unmuted_slot_needs_a_muted_empty_output_and_consistent_proof() {
        let mut f = fixture().frame;
        f.decoders[0][2] = "0".into();
        f.decoders[0][4] = "2".into();
        for slot in 0..2 {
            let peer = 1 - slot;
            let mut req = ["PCM".to_owned(), "PCM".to_owned()];
            req[slot] = "DTS".into();
            assert_eq!(cached_standby(&f, 73, &req), Some(slot));
            assert!(cached_standby(&f, 74, &req).is_none());
            for (i, k, v) in [
                (slot, 1, "1"),
                (peer, 1, "1"),
                (peer, 2, "0"),
                (slot, 3, "DTS"),
                (peer, 3, "PCM"),
            ] {
                let mut bad = f.clone();
                bad.decoders[i][k] = v.into();
                assert!(cached_standby(&bad, 73, &req).is_none());
            }
            let mut bad = f.clone();
            bad.outputs.2[2] = "0".into();
            assert!(cached_standby(&bad, 73, &req).is_none());
            bad = f.clone();
            bad.outputs.3[2] = "2".into();
            assert!(cached_standby(&bad, 73, &req).is_none());
            bad = f.clone();
            bad.decoders[peer] = CLOSED_SLOT.map(String::from);
            req[peer] = "UNKNOWN".into();
            assert_eq!(cached_standby(&bad, 73, &req), Some(slot));
            f.decoders.swap(0, 1);
        }
        let mut s = fixture();
        s.frame = f;
        s.cached = Some(["DTS".into(), "PCM".into()]);
        let mut t = fixture();
        t.frame = s.frame.clone();
        t.cached = Some(["DTS_HD".into(), "PCM".into()]);
        assert!(!s.agrees(&t));
    }
    #[test]
    fn one_tick_dither_and_profile_republication_preserve_quiet_evidence() {
        let m = Monitor::default();
        for i in 0..9 {
            let mut s = fixture();
            s.frame.hdmi[5] = (468751 + i % 2).to_string();
            s.frame.input1 = sha(i.to_string().as_bytes());
            s.frame.edid = s.frame.input1.clone();
            assert!(quiet(&s.frame, 73));
            assert_eq!(m.update(i * 1_030_000, Some(s)), i >= 3);
        }
        assert_eq!(m.last_event.get(), Some(Event::StandbyReady));
        assert!(!m.update(11_000_000, Some(fixture())));
        assert_eq!(m.last_event.get(), Some(Event::StandbyGap));
        assert!(!m.update(12_030_000, Some(fixture())));
        assert!(!m.update(13_060_000, Some(fixture())));
        assert!(m.update(14_090_000, Some(fixture())));
        assert_eq!(m.last_event.get(), Some(Event::StandbyReady));
        let mut changed = fixture();
        changed.frame.arc_fields = json!({"Underflow":"372"});
        assert!(!m.update(14_100_000, Some(changed)));
        assert_eq!(m.last_event.get(), Some(Event::StandbyChanged));
    }

    #[test]
    fn ramps_unknown_clocks_and_real_audio_changes_still_block_release() {
        let m = Monitor::default();
        for i in 0..30 {
            let mut s = fixture();
            s.frame.hdmi[5] = (468751 + i).to_string();
            assert!(!m.update(i * 250_000, Some(s)));
        }
        assert_eq!(m.phase(), Some(Event::StandbyClock));
        for (field, changed) in [
            (0, "0"),
            (1, "0"),
            (2, "DTS_HD"),
            (3, "192000"),
            (4, "5185"),
            (5, "468753"),
            (5, "unknown"),
            (5, "0"),
        ] {
            let mut s = fixture();
            s.frame.hdmi[field] = changed.into();
            assert!(!fixture().agrees(&s));
        }
        for bad in ["0", "-1", "001", "+1", "bad"] {
            let mut s = fixture();
            s.frame.hdmi[5] = bad.into();
            assert!(!adjacent_cts(&s.frame.hdmi, "1"));
        }
        let mut s = fixture();
        s.frame.owner += 1;
        assert!(!fixture().agrees(&s));
        for counter in [
            "calls_seen",
            "hd_status_seen",
            "overrides",
            "input_starts",
            "mute_fixes",
        ] {
            let mut s = fixture();
            s.counters.insert(counter.into(), 1);
            assert!(!fixture().agrees(&s));
        }
    }

    #[test]
    fn wake_or_movement_cancels_standby_evidence() {
        let monitor = Monitor::default();
        assert!(!monitor.update(0, Some(fixture())));
        assert!(!monitor.update(2_200_000, Some(fixture())));
        assert!(!monitor.update(3_200_000, Some(fixture())));
        assert!(monitor.update(4_300_000, Some(fixture())));
        assert!(!monitor.update(4_400_000, None));
        assert!(!monitor.update(5_000_000, Some(fixture())));
        assert!(!monitor.update(6_100_000, Some(fixture())));
        let mut changed = fixture();
        changed.counters.insert("calls_matched".into(), 2);
        assert!(!monitor.update(7_200_000, Some(changed)));
        assert!(!monitor.update(7_330_000, Some(fixture())));
    }
}
