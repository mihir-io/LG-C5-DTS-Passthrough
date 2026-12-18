//! A transaction starts with an observed detour and its acceptance counter.
//! LG can regenerate DTS on its own. Never issue another pulse on a lost reply.
use crate::{check, Decision, Result};
use serde::Deserialize;
use serde_json::json;
const STOCK: &str = "2f3ae2a131c72dcc0f1417739d21b098e60119a0581c94ee9cdc20258cdad5f6";
const TRIAL: &str = "c150d2a9f3783fa9788ba8337c8c2b65b1b5b4c8c6d5c0bb288709cbbbddfb20";
#[derive(Default)]
pub struct Repair {
    kind: String,
    count: u64,
    initial: u64,
    last_start: u64,
    sent: Option<u64>,
    visible: Option<(String, u64)>,
}

#[derive(Deserialize)]
pub struct Check {
    pub kind: String,
    pub start: u64,
    pub count: u64,
    pub profile: String,
    pub port: String,
    pub pins: [u8; 2],
    pub menu: [String; 3],
    pub optical: [String; 4],
    pub output: [String; 3],
    pub earc: String,
    pub measured: u64,
}
impl Repair {
    pub fn pending(&self) -> bool {
        self.sent.is_some()
    }
    pub fn plan(&mut self, at: u64, live: u64, p: Check) -> Result<Decision> {
        check(
            matches!(
                p.kind.as_str(),
                "active"
                    | "orei"
                    | "earc"
                    | "buds"
                    | "speaker"
                    | "optical"
                    | "auto"
                    | "pcm"
                    | "inpcm"
                    | "game"
                    | "deep"
                    | "color"
                    | "optimizer"
            ) && p.start <= at
                && p.start > self.last_start
                && p.start > 0
                && at >= p.measured
                && at - p.measured < 360_000
                && p.measured >= p.start
                && live == p.count
                && p.port == "3"
                && p.pins == [1, 1]
                && p.optical == ["0", "0", "0", "1"]
                && p.output == ["1", "1", "0"]
                && p.earc == "On"
                && p.menu == ["external_arc", "passThrough", "on"]
                && matches!(p.profile.as_str(), STOCK | TRIAL),
            "unowned eARC refresh",
        )?;
        if self.kind.is_empty() {
            self.kind = p.kind.clone();
            self.count = p.count;
            self.initial = p.start;
        }
        check(
            p.kind == self.kind && p.count == self.count && p.start == self.initial,
            "recovery changed",
        )?;
        if let Some(sent) = self.sent {
            check(at - sent < 8_500_000, "EDID request not confirmed")?;
        }
        if self.sent.is_some() && p.profile == TRIAL && p.kind == "auto" {
            self.kind.clear();
            self.sent = None;
            self.visible = None;
            self.last_start = self.initial;
            return Ok(json!({"action":"rejoin"}));
        }
        if self
            .visible
            .as_ref()
            .is_none_or(|(block, _)| block != &p.profile)
        {
            self.visible = Some((p.profile, at));
            return Ok(json!({"action":"observe"}));
        }
        let stable = self.visible.as_ref().ok_or("unobserved EDID")?.1;
        let hold = if matches!(self.kind.as_str(), "active" | "orei") {
            620_000
        } else {
            1_450_000
        };
        if at - stable < hold {
            return Ok(json!({"action":"observe"}));
        }
        if p.profile == TRIAL {
            self.kind.clear();
            self.sent = None;
            self.visible = None;
            self.last_start = self.initial;
            return Ok(json!({"action":"rejoin"}));
        }
        check(
            !matches!(self.kind.as_str(), "earc" | "other" | "app" | "home"),
            "LG readback only",
        )?;
        if self.sent.is_some() {
            return Ok(json!({"action":"observe"}));
        }
        self.sent = Some(at);
        Ok(json!({"action":"publish","port":3,"block":"320f7f071507505706003d1ec05f7e07675400"}))
    }
}
