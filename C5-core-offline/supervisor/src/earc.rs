//! C5 + OREI. A format notification can precede physical activation. While
//! pending, neither new playback nor lease renewal is authorized.
use crate::{check, Decision, Result};
use serde::Deserialize;
use serde_json::json;

const P1: &str = "29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a";
const P3: &str = "c150d2a9f3783fa9788ba8337c8c2b65b1b5b4c8c6d5c0bb288709cbbbddfb20";
#[derive(Deserialize)]
pub struct Route {
    pub front: String,
    pub menu: [String; 3],
    pub codec: String,
    pub hz: String,
    pub decoder: String,
    pub started: String,
    pub mute: String,
    pub hardware: String,
    pub output_mute: String,
    pub clock: [String; 4],
    pub profile: String,
    pub activation: String,
    pub cables: [u8; 2],
    pub accepts: u64,
}
impl Route {
    fn normal(&self) -> bool {
        self.menu == ["external_arc", "passThrough", "on"]
            && self.cables == [1, 1]
            && self.activation == "eARC"
            && self.hardware == "On"
            && self.output_mute == "0"
    }
    fn source(&self) -> bool {
        match self.front.as_str() {
            "1" => self.profile == P1 && self.decoder == "HDMI_PORT3",
            "3" => self.profile == P3 && self.decoder == "HDMI_PORT1",
            _ => false,
        }
    }
    fn clocked(&self) -> bool {
        self.clock[..2] == ["1", "1"]
            && self.clock[2..]
                .iter()
                .all(|v| v.parse::<u32>().is_ok_and(|x| x > 0))
    }
    fn dts(&self) -> bool {
        matches!(
            (self.codec.as_str(), self.hz.as_str()),
            ("DTS", "48000") | ("DTS_HD" | "DTS_HD_HRA", "192000")
        )
    }
}
#[derive(Deserialize)]
pub struct Arm {
    sample: u64,
    armed: u64,
    back: u64,
    count: u64,
}
#[derive(Default)]
pub struct Earc {
    arm: Option<Arm>,
    first: Option<u64>,
    on: Option<u64>,
    codec: String,
    pub accepts: Option<u64>,
    pub live: Option<(String, u64)>,
    lost: [bool; 2],
    up: [Option<u64>; 2],
    confirmed: bool,
    off_since: Option<u64>,
    pub menu_at: Option<u64>,
}
impl Earc {
    // Optical and in-flight core events share the hardware counter. Retire
    // the old HDMI evidence so it cannot satisfy an eARC return.
    pub(crate) fn boundary(&mut self, count: u64) -> Result<()> {
        check(
            !self.pending()
                && self.arm.is_none()
                && self.accepts.unwrap_or(0).checked_add(1) == Some(count),
            "unrelated output status",
        )?;
        self.accepts = Some(count);
        self.live = None;
        self.off_since = None;
        Ok(())
    }
    pub fn menu(
        &mut self,
        since: u64,
        issued: u64,
        reply: u64,
        now: u64,
        retried: bool,
    ) -> Result<Decision> {
        check(
            since <= issued
                && issued <= reply
                && reply <= now
                && now - since < if retried { 5_000_000 } else { 4_000_000 }
                && now - issued < 4_000_000
                && self.menu_at.is_none_or(|t| reply >= t),
            "expired menu response",
        )?;
        self.menu_at = Some(reply);
        Ok(json!({"action":"refresh","next_us":reply+650_000}))
    }
    pub fn arm(&mut self, at: u64, a: Arm) -> Result<Decision> {
        check(
            self.first.is_none()
                && a.back < a.sample
                && a.sample <= a.armed
                && a.armed <= at
                && a.armed - a.sample <= 700_000
                && a.sample - a.back > 1_400_000
                && a.sample - a.back < 7_900_000
                && self.accepts.is_none_or(|n| n == a.count),
            "unarmed eARC return",
        )?;
        self.arm = Some(a);
        self.live = None;
        Ok(json!({"action":"armed","renew":false}))
    }
    pub fn candidate(&mut self, at: u64, r: Route) -> Result<Decision> {
        let a = self.arm.as_ref().ok_or("unsolicited early callback")?;
        let first = *self.first.get_or_insert(at);
        check(
            at >= first
                && first >= a.armed
                && first - a.armed <= 1_100_000
                && first - a.sample <= 1_500_000
                && first - a.back > 1_400_000
                && first - a.back < 8_300_000
                && at - first < 800_000
                && a.count.checked_add(1) == Some(r.accepts)
                && r.front == "3"
                && r.source()
                && r.cables == [1, 1]
                && r.clocked()
                && r.dts()
                && r.output_mute == "0"
                && r.menu == ["external_arc", "passThrough", "on"]
                && (self.codec.is_empty() || self.codec == r.codec),
            "invalid provisional eARC status",
        )?;
        if r.hardware == "On" {
            self.on.get_or_insert(at);
        } else {
            check(
                r.hardware == "Off" && self.on.is_none(),
                "lost provisional eARC",
            )?
        }
        self.codec = r.codec;
        Ok(json!({"action":"hold","renew":false}))
    }
    pub fn confirm(&mut self, at: u64, r: Route) -> Result<Decision> {
        let first = self.first.ok_or("no candidate")?;
        let on = self.on.ok_or("no physical eARC")?;
        check(
            on - first < 800_000
                && at - first < 1_300_000
                && r.normal()
                && r.source()
                && r.front == "3"
                && r.clocked()
                && r.dts()
                && self.codec == r.codec
                && self
                    .arm
                    .as_ref()
                    .is_some_and(|a| a.count.checked_add(1) == Some(r.accepts)),
            "late or changed eARC return",
        )?;
        self.confirmed = true;
        Ok(json!({"action":"check_output","renew":false}))
    }
    pub fn pending(&self) -> bool {
        self.first.is_some()
    }
    pub fn proof(
        &mut self,
        start: u64,
        at: u64,
        codec: String,
        slot: usize,
        log: &[String],
    ) -> Result<Decision> {
        if self.pending() {
            check(
                self.confirmed
                    && self.codec == codec
                    && self.arm.as_ref().is_some_and(|a| a.back == start),
                "unconfirmed handover",
            )?;
        } else {
            check(
                self.live
                    .as_ref()
                    .is_some_and(|(c, t)| *c == codec && *t >= start && at - *t <= 1_500_000),
                "no live eARC carrier",
            )?;
        }
        let cb = crate::output::verify(log, start, at, &codec, slot, true)?;
        if let Some(first) = self.first {
            check(cb.abs_diff(first) < 800_000, "stale output")?;
            // The early path can finish without a normal route sample in
            // between. Commit the verified counter once. A later sample
            // during cable debounce must still reject a *new* acceptance.
            let prior = self.arm.as_ref().ok_or("missing counter baseline")?.count;
            let next = prior.checked_add(1).ok_or("exhausted acceptance counter")?;
            check(
                self.accepts.is_none_or(|v| v == prior || v == next),
                "unrelated status while pending",
            )?;
            self.accepts = Some(next);
        }
        self.arm = None;
        self.first = None;
        self.on = None;
        self.confirmed = false;
        self.codec.clear();
        Ok(json!({"action":"verified","callback":cb,"codec":codec}))
    }
    pub fn route(&mut self, at: u64, r: Route) -> Result<Decision> {
        check(
            ["0", "1"].contains(&r.started.as_str())
                && ["0", "1"].contains(&r.mute.as_str())
                && ["0", "1"].contains(&r.output_mute.as_str())
                && ["On", "Off"].contains(&r.hardware.as_str())
                && r.cables.iter().all(|x| *x <= 1)
                && matches!(r.menu[1].as_str(), "passThrough" | "pcm" | "auto")
                && matches!(r.menu[2].as_str(), "off" | "on"),
            "invalid eARC flags",
        )?;
        if let Some(n) = self.accepts {
            check(
                r.accepts >= n && r.accepts - n <= 1,
                "eARC counter discontinuity",
            )?
        }
        let changed = self.accepts.is_some_and(|n| n < r.accepts);
        self.accepts = Some(r.accepts);
        self.live = None;
        if let Some(first) = self.first {
            check(
                at - first
                    < if self.on.is_some() {
                        1_300_000
                    } else {
                        800_000
                    },
                "expired provisional status",
            )?;
            return Ok(json!({"action":"hold","renew":false}));
        }
        let mut wait = false;
        for i in 0..2 {
            if r.cables[i] == 0 {
                self.lost[i] = true;
                self.up[i] = None;
                wait = true
            } else if self.lost[i] {
                if at - *self.up[i].get_or_insert(at) < 620_000 {
                    wait = true
                } else {
                    self.lost[i] = false;
                    self.up[i] = None;
                }
            }
        }
        let app = !matches!(r.front.as_str(), "1" | "3");
        let diverted = r.menu != ["external_arc", "passThrough", "on"];
        let (phase, renew) = if wait || app || diverted {
            self.off_since = None;
            check(!changed, "DTS accepted on suspended route")?;
            ("suspend", true)
        } else if !r.normal() {
            check(
                !changed && at - *self.off_since.get_or_insert(at) < 16_000_000,
                "unexpected eARC loss",
            )?;
            ("wait", false)
        } else {
            self.off_since = None;
            if !r.source() || r.started != "1" || r.mute != "0" || !r.clocked() {
                ("wait", !changed)
            } else if r.dts() {
                self.live = Some((r.codec.clone(), at));
                self.arm = None;
                (if r.codec == "DTS" { "core" } else { "hd" }, true)
            } else {
                check(!changed, "unexpected status on stock format")?;
                (
                    if matches!(
                        r.codec.as_str(),
                        "DTS" | "DTS_HD" | "DTS_HD_HRA" | "NO_AUDIO" | "UNKNOWN" | "DEFAULT"
                    ) {
                        "wait"
                    } else {
                        "stock"
                    },
                    true,
                )
            }
        };
        Ok(json!({"action":phase,"renew":renew && self.arm.is_none() &&
   (phase=="suspend" || self.menu_at.is_none_or(|t|at.saturating_sub(t)<4_000_000))}))
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn optical_callback_retires_prior_hdmi_proof() {
        let mut e = Earc::default();
        e.route(10, sample(1, [1, 1])).unwrap();
        assert!(e.boundary(1).is_err());
        assert!(e.boundary(3).is_err());
        e.boundary(2).unwrap();
        assert!(e.live.is_none());
        assert!(e.boundary(2).is_err());
        assert!(e.route(12, sample(3, [1, 1])).is_ok());
    }
    fn sample(count: u64, pins: [u8; 2]) -> Route {
        serde_json::from_value(
            json!({"front":"3","menu":["external_arc","passThrough","on"],
            "codec":"DTS_HD","hz":"192000","decoder":"HDMI_PORT1","started":"1","mute":"0",
            "hardware":"On","output_mute":"0","clock":["1","1","1","1"],"profile":P3,
            "activation":"eARC","cables":pins,"accepts":count}),
        )
        .unwrap()
    }
    #[test]
    fn early_status_is_recorded_once_during_debounce() {
        let mut e = Earc::default();
        e.route(10, sample(1, [1, 0])).unwrap();
        e.arm(
            2_000_000,
            Arm {
                sample: 1_900_000,
                armed: 2_000_000,
                back: 100,
                count: 1,
            },
        )
        .unwrap();
        e.candidate(2_010_000, sample(2, [1, 1])).unwrap();
        e.confirm(2_110_000, sample(2, [1, 1])).unwrap();
        let log=["[2.004000] hd status codec=7 output-type=3 matched=0 adec0-codec=51 started=1 decoder=0: accepted",
        "[2.005000] eARC Output Format : 1, 192000",
        "[2.006000] _cb_output_status ARC ??? 8 ch 0 acmod 192000 Hz"].map(String::from);
        assert!(e.proof(100, 2_120_000, "DTS_HD".into(), 0, &[]).is_err());
        assert_eq!(e.accepts, Some(1));
        e.proof(100, 2_120_000, "DTS_HD".into(), 0, &log).unwrap();
        assert_eq!(
            e.route(2_150_000, sample(2, [1, 1])).unwrap()["action"],
            "suspend"
        );
        assert!(e.route(2_400_000, sample(3, [1, 1])).is_err());
    }
}
