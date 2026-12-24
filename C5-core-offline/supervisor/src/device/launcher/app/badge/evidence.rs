//! Keep UI evidence independent of the recovery path. LG uses reversed
//! port numbers in the decoder status. CurCodec can be UNKNOWN for DTS.
use super::*;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(super) struct Reading {
    pub socket: usize,
    pub mode: &'static str,
}

fn input_format(input: &[String; 6]) -> Option<&'static str> {
    if !Frame::has_clock(input) {
        return None;
    }
    match (input[2].as_str(), input[3].as_str()) {
        ("DTS", "48000") => Some("DTS"),
        ("DTS_HD", "192000") => Some("DTS_HD"),
        _ => None,
    }
}

fn choose(mode: &'static str, slots: &[String; 2], output: &str) -> Result<Reading> {
    use crate::device::audio::fields;
    let mut socket = None;
    for d in slots {
        let [started] = fields(d, "", ["Start"])?;
        if started == "0" {
            continue;
        }
        let [open, muted, link, codec] = fields(d, "", ["Open", "Mute", "Connect", "UserCodec"])?;
        check(
            started == "1" && socket.is_none() && open == "1" && muted == "0" && codec == mode,
            "inactive decoder",
        )?;
        socket = (1..=4).find(|n| link == format!("HDMI_PORT{}", 4 - n));
        check(socket.is_some(), "not HDMI")?;
    }
    let arc = fields(
        output,
        "[ARC]",
        ["Open", "Connect", "Mute", "OutputCodec", "ArcOnOff"],
    )?;
    check(
        arc == ["1", "1", "0", "Pass-Through", "0"]
            && fields(output, "[EARC]", ["EArcOnOff"])? == ["On"],
        "no active eARC",
    )?;
    Ok(Reading {
        socket: socket.ok_or("no running audio")?,
        mode,
    })
}

pub(super) fn read(id: u64) -> Result<Reading> {
    let mode = input_format(&Frame::input()?).ok_or("no DTS")?;
    check(
        id != 0
            && owner()? == id
            && number("/sys/module/earc_route/parameters/hd_status_accepts")? > 0,
        "no accepted audio",
    )?;
    let slots = [
        text("/proc/lgtv-driver/audio/adec.p0")?,
        text("/proc/lgtv-driver/audio/adec.p1")?,
    ];
    let output = text("/proc/lgtv-driver/audio/sndout")?;
    let value = choose(mode, &slots, &output)
        .inspect_err(|reason| syslog::reason("passthrough_wait", reason))?;
    check(
        owner()? == id && input_format(&Frame::input()?) == Some(mode),
        "changed stream",
    )?;
    if let (Ok([underflow]), Ok([channels, kind])) = (
        crate::device::audio::fields(&output, "[ARC]", ["Underflow"]),
        crate::device::audio::fields(&output, "[EARC]", ["Channel_num", "Codec_type"]),
    ) {
        syslog::detail(
            "passthrough",
            format_args!(
                "port={} codec={} route=Earc arc_uf={} earc={},{}",
                value.socket,
                value.mode,
                underflow.parse::<u64>().unwrap_or(0),
                kind.parse::<u32>().unwrap_or(0),
                channels.parse::<u32>().unwrap_or(0)
            ),
        );
    }
    Ok(value)
}

#[cfg(test)]
mod tests {
    use super::*;
    const OUTPUT:&str="[ARC]\nOpen=1\nConnect=1\nMute=0\nOutputCodec=Pass-Through\nArcOnOff=0\n[EARC]\nEArcOnOff=On\n";
    #[test]
    fn signals() {
        for (codec, hz, ok) in [
            ("DTS", "48000", true),
            ("DTS_HD", "192000", true),
            ("AC3", "48000", false),
            ("PCM", "48000", false),
            ("DTS", "192000", false),
            ("DTS_HD", "48000", false),
        ] {
            let mut f = ["1", "1", codec, hz, "5184", "468750"].map(String::from);
            assert_eq!(input_format(&f).is_some(), ok);
            f[1] = "0".into();
            assert_eq!(input_format(&f), None);
        }
    }
    #[test]
    fn both_slots_all_inputs_and_invalid_routes() {
        for mode in ["DTS", "DTS_HD"] {
            for socket in 1..=4 {
                let d=format!("Start=1\nOpen=1\nConnect=HDMI_PORT{}\nUserCodec={mode}\nMute=0\nCurCodec=UNKNOWN\n",4-socket);
                let mut slots = [d.clone(), "Start=0\n".to_string()];
                for _ in 0..2 {
                    assert_eq!(
                        choose(mode, &slots, OUTPUT).unwrap(),
                        Reading { socket, mode }
                    );
                    slots.reverse();
                }
                for (from, to) in [
                    ("Mute=0", "Mute=1"),
                    ("Pass-Through", "PCM"),
                    ("=On", "=Off"),
                    ("Connect=1", "Connect=0"),
                ] {
                    assert!(choose(mode, &slots, &OUTPUT.replace(from, to)).is_err());
                }
                for (from, to) in [
                    ("Mute=0", "Mute=1"),
                    ("Start=1", "Start=0"),
                    ("HDMI_PORT", "APP"),
                    ("UserCodec=", "UserCodec=PCM"),
                ] {
                    slots[0] = d.replace(from, to);
                    assert!(choose(mode, &slots, OUTPUT).is_err());
                }
                assert!(choose(mode, &[d.clone(), d], OUTPUT).is_err());
            }
        }
    }
}
