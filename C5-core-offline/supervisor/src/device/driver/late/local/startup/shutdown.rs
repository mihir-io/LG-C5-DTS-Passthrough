//! Active Standby can leave the HDMI clock and format unchanged. Require
//! LG's completed power transition, stopped slots and muted outputs together.
use super::*;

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

#[derive(PartialEq)]
struct Sample {
    frame: Frame,
    counters: crate::Stats,
}
fn sample(id: u64) -> Result<Sample> {
    check(asleep(&luna("power", json!({}))?), "outside standby")?;
    // The decoder slots and outputs are shared by every input. Port one
    // supplies a consistent EDID sample, without selecting any source.
    let mut f = Frame::read(1)?;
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
    check(quiet(&f, id), "standby audio busy")?;
    f.begin = 0;
    f.end = 0;
    f.outputs.0 = 0;
    Ok(Sample {
        frame: f,
        counters: counters()?,
    })
}

#[derive(Default)]
pub(super) struct Monitor {
    prior: Cell<Option<(u64, u64, Sample)>>,
    stable: Cell<bool>,
}
impl Monitor {
    fn update(&self, t: u64, sample: Option<Sample>) -> bool {
        let previous = self.prior.take();
        self.stable.set(false);
        let Some(s) = sample else {
            return false;
        };
        // A long gap cannot count as evidence of quiet hardware.
        let since = match previous {
            Some((start, last, old))
                if old == s && t.checked_sub(last).is_some_and(|dt| dt <= 2_000_000) =>
            {
                start
            }
            _ => t,
        };
        self.prior.set(Some((since, t, s)));
        self.stable.set(t.saturating_sub(since) >= 2_100_000);
        self.ready()
    }
    pub(super) fn ready(&self) -> bool {
        self.stable.get()
    }
    pub(super) fn observe(&self, id: u64) -> bool {
        let s = sample(id).ok();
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
