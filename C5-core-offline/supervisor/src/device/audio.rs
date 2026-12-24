use super::io::*;
use super::*;
use std::collections::BTreeMap;

pub(super) fn fields<const N: usize>(
    s: &str,
    section: &str,
    keys: [&str; N],
) -> Result<[String; N]> {
    let mut active = section.is_empty();
    let mut values = BTreeMap::new();
    for row in s.lines() {
        if row.starts_with('[') && !section.is_empty() {
            if active {
                break;
            }
            active = row == section
        } else if active {
            if let Some((k, v)) = row.split_once('=') {
                values.insert(k, v);
            }
        }
    }
    let mut ret: [String; N] = std::array::from_fn(|_| String::new());
    for (i, k) in keys.iter().enumerate() {
        let v = values.get(k).ok_or("missing audio field")?;
        check(v.len() <= 96, "audio field length")?;
        ret[i] = v.to_string();
    }
    Ok(ret)
}
#[derive(Debug, Clone, serde::Serialize, serde::Deserialize, PartialEq)]
pub(super) struct Frame {
    pub begin: u64,
    pub end: u64,
    pub owner: u64,
    pub hdmi: [String; 6],
    pub decoders: Vec<[String; 6]>,
    pub outputs: (u64, [String; 8], [String; 6], [String; 3]),
    pub arc_on: String,
    pub arc_fields: Value,
    #[serde(default)]
    pub optic_fields: Value,
    pub edid: String,
    pub input1: String,
}
impl Frame {
    pub fn input() -> Result<[String; 6]> {
        let input = fields(
            &text("/proc/lgtv-driver/audio/hdmi")?,
            "",
            [
                "HDMIConnected",
                "AudioData",
                "Codec",
                "SamplingRate",
                "N",
                "CTS",
            ],
        )?;
        launcher::syslog::input(&input);
        Ok(input)
    }
    pub fn read(port: usize) -> Result<Self> {
        let begin = now();
        let id = owner()?;
        let hdmi = Self::input()?;
        let mut decoders = Vec::new();
        for n in 0..4 {
            let path = format!("/proc/lgtv-driver/audio/adec.p{n}");
            if n > 1 && !std::path::Path::new(&path).exists() {
                continue;
            }
            decoders.push(fields(
                &text(&path)?,
                "",
                ["Connect", "Start", "Mute", "CurCodec", "SrcChannel", "Open"],
            )?);
        }
        let s = text("/proc/lgtv-driver/audio/sndout")?;
        let stamp = now();
        let opt = fields(
            &s,
            "[OPTIC]",
            [
                "Open",
                "Connect",
                "Light",
                "Mute",
                "OutputCodec",
                "Codec_type",
                "Channel_num",
                "Sample_rate",
            ],
        )?;
        let arc = fields(
            &s,
            "[ARC]",
            [
                "Open",
                "Connect",
                "Mute",
                "OutputCodec",
                "Codec_type",
                "Channel_num",
            ],
        )?;
        let earc = fields(&s, "[EARC]", ["EArcOnOff", "Codec_type", "Channel_num"])?;
        let [arc_on, underflow] = fields(&s, "[ARC]", ["ArcOnOff", "Underflow"])?;
        let [mode, optical_underflow, mix] =
            fields(&s, "[OPTIC]", ["OpticMode", "Underflow", "Mix_option"])?;
        let input1 = edid(1)?;
        let edid = if port == 1 {
            input1.clone()
        } else {
            edid(port)?
        };
        check(owner()? == id, "changed driver mid-frame")?;
        let end = now();
        check(end - begin < 360000, "stale audio frame")?;
        let f = Self {
            begin,
            end,
            owner: id,
            hdmi,
            decoders,
            outputs: (stamp, opt, arc, earc),
            arc_on,
            arc_fields: json!({"Underflow":underflow}),
            optic_fields: json!({"mode":mode,"underflow":optical_underflow,"mix":mix}),
            edid,
            input1,
        };
        launcher::syslog::frame(&f);
        Ok(f)
    }
    pub fn underflow(&self) -> Result<u64> {
        self.arc_fields["Underflow"]
            .as_str()
            .and_then(|s| s.parse().ok())
            .ok_or("underflow field")
    }
    pub fn clocked(&self) -> bool {
        Self::has_clock(&self.hdmi)
    }
    pub fn has_clock(hdmi: &[String; 6]) -> bool {
        hdmi[..2] == ["1", "1"]
            && hdmi[4..]
                .iter()
                .all(|s| s.parse::<u64>().is_ok_and(|n| n > 0))
    }
    pub fn output(&self, enhanced: bool) -> bool {
        self.arc_on == if enhanced { "0" } else { "1" }
            && self.outputs.1[..4] == ["0", "0", "0", "1"]
            && self.outputs.2[..3] == ["1", "1", "0"]
            && self.outputs.3[0] == if enhanced { "On" } else { "Off" }
    }
    pub fn pcm(&self, enhanced: bool) -> bool {
        self.pcm_at(enhanced, 1)
    }
    fn pcm_at(&self, enhanced: bool, slot: usize) -> bool {
        self.clocked()
            && self.hdmi[2..4] == ["PCM", "48000"]
            && self.output(enhanced)
            && if enhanced {
                matches!(self.outputs.2[3].as_str(), "Pass-Through" | "PCM")
                    && self.outputs.3[1..] == ["1", "2"]
            } else {
                self.outputs.2[3..] == ["PCM", "1", "2"]
            }
            && self
                .decoders
                .get(slot)
                .is_some_and(|d| d == &["HDMI_PORT3", "1", "0", "PCM", "2", "1"])
            && self
                .decoders
                .iter()
                .enumerate()
                .all(|(n, d)| n == slot || d[1] == "0")
    }
    // Slot allocation can reverse when webOS boots into the other input.
    // The physical HDMI 1 socket, format and complete stereo path are fixed.
    pub(super) fn fixture_pcm(&self) -> Option<usize> {
        (self.decoders.len() == 2).then(|| (0..2).find(|&slot| self.pcm_at(true, slot)))?
    }
    pub fn route(
        &self,
        front: &str,
        menu: &[String; 5],
        pins: [u8; 2],
        count: u64,
    ) -> Result<Value> {
        let d = if self.decoders.first().is_some_and(|d| d[1] == "1") {
            &self.decoders[0]
        } else {
            self.decoders.get(1).ok_or("missing decoder")?
        };
        Ok(
            json!({"front":front,"menu":menu[..3],"codec":self.hdmi[2],"hz":self.hdmi[3],"decoder":d[0],"started":d[1],"mute":d[2],
 "hardware":self.outputs.3[0],"output_mute":self.outputs.2[2],"clock":[self.hdmi[0],self.hdmi[1],self.hdmi[4],self.hdmi[5]],
 "profile":self.edid,"activation":if self.outputs.3[0]=="On"{"eARC"}else{"None"},"cables":pins,"accepts":count}),
        )
    }
}
pub(super) fn counters() -> Result<crate::Stats> {
    let mut result = crate::Stats::new();
    for k in "mode selftest_passed gate_open gate_opened_by_us probe_registered hd_probes_registered input_probes_registered mute_registered mute_fixes format_changes app_route app_overrides mix_clears hd_name_fixes input_starts input_properties overrides calls_matched hd_status_accepts hd_status_seen calls_seen".split_whitespace(){
 result.insert(k.to_owned(),number(&format!("/sys/module/earc_route/parameters/{k}"))?);
 }
    Ok(result)
}
pub(super) fn stable_pcm(enhanced: bool, id: u64) -> Result<Frame> {
    stable_binding(id, |f| f.pcm(enhanced).then_some(1))
}
pub(super) fn stable_fixture_pcm() -> Result<Frame> {
    stable_binding(0, Frame::fixture_pcm)
}
fn stable_binding(id: u64, select: impl Fn(&Frame) -> Option<usize>) -> Result<Frame> {
    let deadline = now() + 6_000_000;
    let mut last = None;
    loop {
        let f = Frame::read(1)?;
        check(f.owner == id, "PCM driver ownership")?;
        let sample = if let Some(slot) = select(&f) {
            Some((slot, f.underflow()?))
        } else {
            None
        };
        if sample.is_some() && sample == last {
            return Ok(f);
        }
        last = sample;
        check(now() < deadline, "no stable PCM")?;
        sleep(210)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn section_bounds() {
        assert_eq!(
            fields(
                "[OPTIC]\nMute=1\n[ARC]\nMute=0\n[EARC]\nMute=1",
                "[ARC]",
                ["Mute"]
            )
            .unwrap(),
            ["0"]
        );
        assert!(fields("[ARC]\nOpen=1\n[EARC]\nMute=1", "[ARC]", ["Mute"]).is_err());
    }
}
