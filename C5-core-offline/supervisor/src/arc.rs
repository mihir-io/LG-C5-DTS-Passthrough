//! Direct RX-V571 ARC. Keep LG's published receiver template separate from
//! what the two *sources* are allowed to see. Digests pin the entire EDID.
use crate::{check, Decision, Result};
use serde::Deserialize;
use serde_json::json;
use std::collections::VecDeque;

pub(crate) const STOCK: [&str; 2] = [
    "86eaa8263aef83d3fe5c89c61f3491374dc2349ee189faef203557a89a0a3f48",
    "6ee42d1d99835954ce5caea4fd71a56a9ba0fc237748a81a0f3ad3bbfc18330a",
];
pub(crate) const WIDE: [&str; 4] = [
    "19cdff3150434c0a88469b2e739b73175098bf6615090186111016763fd7cb69",
    "788a59046cfef3a4e5167b94473161871910b5df267d0c6798e22a8f982e09c7",
    "5a2063cfa0108c11a77bef3b30b491a9dc74998e904e8e79427e4c32ba13f24f",
    "35c6115a788519e03fdf75be691c61638800605c57d6c100d938b5085bf36427",
];
pub const CORE: [&str; 2] = [
    "a51d710b4a06a9c711607e2a1a98eb9665de7de59c9e7590e246b2c4943557a0",
    "f2e4c2b36cb7f3aea9799bf26657a14a9349cddfccb1a54778bf2c005f204012",
];
const BLOCK: &str = "290957071507503d04c0";

#[derive(Deserialize)]
pub struct Link {
    pub links: [String; 4],
    pub activation: String,
    pub receiver: String,
    pub profile: String,
    pub device: String,
    pub model: String,
    pub menu: [String; 5],
    pub arc_on: String,
    pub earc: String,
    pub output: [String; 3],
    pub optical: [String; 3],
    pub capabilities: Vec<String>,
    pub receiver_port: u8,
}
impl Link {
    fn validate(&self) -> Result<()> {
        check(
            self.activation == "ARC"
                && self.device == "arc"
                && self.profile == "AC3"
                && self.receiver == "2c0957071507503d1ec05f7e07"
                && self.model == "TrueHD+dts"
                && self.menu == ["external_arc", "passThrough", "on", "bitstream", "on"]
                && self.arc_on == "1"
                && self.earc == "Off"
                && self.output == ["1", "1", "0"]
                && self.optical == ["0", "0", "0"]
                && self.capabilities == ["DD", "PCM"]
                && self.receiver_port == 2,
            "direct ARC topology",
        )?;
        check(
            self.links[1] == WIDE[1] && self.links[3] == WIDE[3],
            "unowned HDMI change",
        )
    }
}

#[derive(Deserialize)]
pub struct Frame {
    begin: u64,
    end: u64,
    owner: u64,
    hdmi: [String; 6],
    decoders: Vec<[String; 6]>,
    outputs: (u64, Vec<String>, Vec<String>, Vec<String>),
    arc_on: String,
    edid: String,
    input1: Option<String>,
    arc_fields: Fields,
}
#[derive(Deserialize)]
struct Fields {
    #[serde(rename = "Underflow")]
    underflow: String,
}

#[derive(Clone, PartialEq)]
struct Lock {
    slot: usize,
    channels: String,
    output: Vec<String>,
    underflow: String,
}
#[derive(Default)]
pub struct Arc {
    planned: bool,
    pub ready: bool,
    pub away: bool,
    pub verified: bool,
    port: u8,
    since: u64,
    accept_base: u64,
    last_end: u64,
    frames: VecDeque<(u64, u64, Option<Lock>)>,
    held: Option<Lock>,
    stable_from: Option<u64>,
}
impl Arc {
    pub fn interval(&self) -> Result<(u64, u64)> {
        check(
            self.verified && self.held.is_some(),
            "unverified ARC interval",
        )?;
        Ok((self.stable_from.ok_or("missing ARC start")?, self.last_end))
    }
    pub fn plan(&mut self, l: Link) -> Result<Decision> {
        l.validate()?;
        check(!self.planned && !self.ready, "unsolicited EDID change")?;
        let mut ports = vec![];
        for i in [1usize, 0] {
            let actual = &l.links[i * 2];
            if actual == CORE[i] {
                continue;
            }
            check(
                actual == WIDE[i * 2] || actual == STOCK[i],
                "unknown source profile",
            )?;
            ports.push(i * 2 + 1);
        }
        self.planned = true;
        Ok(json!({"action":"restrict","ports":ports,"block":BLOCK}))
    }
    pub fn readback(&mut self, l: Link, at: u64, count: u64) -> Result<Decision> {
        l.validate()?;
        check(
            self.planned && l.links[0] == CORE[0] && l.links[2] == CORE[1],
            "source limit readback",
        )?;
        self.planned = false;
        self.away = false;
        self.begin(3, at, count)
    }
    fn begin(&mut self, port: u8, at: u64, count: u64) -> Result<Decision> {
        self.ready = true;
        self.port = port;
        self.since = at;
        self.accept_base = count;
        self.frames.clear();
        self.held = None;
        self.stable_from = None;
        self.verified = false;
        Ok(json!({"action":"listen","port":port}))
    }
    pub fn change(&mut self, to: u8, at: u64, count: u64) -> Result<Decision> {
        check(self.verified && self.ready, "unverified stream")?;
        match (self.port, to) {
            (3, 1) | (1, 3) => self.begin(to, at, count),
            (3, 0) => {
                self.ready = false;
                self.away = true;
                self.verified = false;
                self.held = None;
                Ok(json!({"action":"suspend"}))
            }
            _ => Err("unexpected transition"),
        }
    }
    pub fn frame(&mut self, f: Frame, owner: u64, now: u64) -> Result<Decision> {
        let (stamp, opt, out, earc) = &f.outputs;
        check(
            f.owner == owner
                && f.begin >= self.last_end
                && f.begin <= *stamp
                && *stamp <= f.end
                && f.end <= now
                && now - f.begin < 300_000
                && opt.get(..3).is_some_and(|v| v == ["0", "0", "0"])
                && earc.first().is_some_and(|x| x == "Off")
                && matches!(f.hdmi[2].as_str(), "DTS" | "PCM" | "NO_AUDIO"),
            "invalid ARC observation",
        )?;
        if self.away {
            self.last_end = f.end;
            return Ok(json!({"action":"suspend"}));
        }
        let dts = self.port == 3;
        check(
            self.ready
                && f.begin >= self.since
                && f.arc_on == "1"
                && f.edid == CORE[usize::from(dts)]
                && f.input1.as_deref().is_none_or(|s| s == CORE[0]),
            "changed ARC source",
        )?;
        let audio = out.get(..3).is_some_and(|v| v == ["1", "1", "0"])
            && out
                .get(3)
                .is_some_and(|s| s == "Pass-Through" || !dts && s == "PCM");
        let codec = if dts { "DTS" } else { "PCM" };
        let live = f.hdmi[..4] == ["1", "1", codec, "48000"]
            && f.hdmi[4..]
                .iter()
                .all(|v| v.parse::<u32>().is_ok_and(|x| x > 0));
        let mut active = f.decoders.iter().enumerate().filter(|(_, d)| d[1] == "1");
        let lock = active
            .next()
            .filter(|(i, d)| {
                audio
                    && live
                    && *i < 2
                    && active.next().is_none()
                    && d[2] == "0"
                    && d[5] == "1"
                    && if dts {
                        d[0] == "HDMI_PORT1"
                            && matches!(d[3].as_str(), "DTS" | "UNKNOWN")
                            && matches!(d[4].as_str(), "2" | "6")
                    } else {
                        d[0] == "HDMI_PORT3" && d[3] == "PCM"
                    }
            })
            .map(|(slot, d)| Lock {
                slot,
                channels: d[4].clone(),
                output: out.clone(),
                underflow: f.arc_fields.underflow,
            });
        if let Some(saved) = &self.held {
            check(
                Some(saved) == lock.as_ref() && f.begin - self.last_end < 550_000,
                "lost stable ARC audio",
            )?;
        }
        if f.begin - self.last_end >= 550_000
            || lock.is_none()
            || self.frames.back().is_some_and(|v| v.2 != lock)
        {
            self.frames.clear();
        }
        self.last_end = f.end;
        self.frames.push_back((f.begin, f.end, lock.clone()));
        while self.frames.front().is_some_and(|v| f.end - v.1 > 2_300_000) {
            self.frames.pop_front();
        }
        check(self.frames.len() <= 128, "sample flood")?;
        let span = f.end - self.frames[0].0;
        // HDMI 1 is the short, independently clocked PCM control.
        if self.frames.len() >= 5 && span >= if dts { 1_600_000 } else { 900_000 } {
            if lock.is_some() {
                self.stable_from.get_or_insert(self.frames[0].0);
            }
            self.held = lock;
        }
        Ok(json!({"action":if self.held.is_some(){"stable"}else{"wait"}}))
    }
    pub fn verify(&mut self, now: u64, count: u64, log: &[String]) -> Result<Decision> {
        let held = self.held.as_ref().ok_or("no stable ARC tail")?;
        let dts = self.port == 3;
        check(
            self.ready
                && !self.verified
                && now >= self.last_end
                && now - self.last_end < 2_500_000
                && count == self.accept_base + u64::from(dts),
            "ARC callback count or freshness",
        )?;
        let cb = crate::output::verify(
            log,
            self.since,
            now,
            if dts { "DTS" } else { "PCM" },
            held.slot,
            false,
        )?;
        check(cb <= self.frames[0].0, "callback after locked interval")?;
        self.verified = true;
        Ok(
            json!({"action":"verified","codec":if dts{"DTS"}else{"PCM"},"callback":cb,"slot":held.slot}),
        )
    }
}
