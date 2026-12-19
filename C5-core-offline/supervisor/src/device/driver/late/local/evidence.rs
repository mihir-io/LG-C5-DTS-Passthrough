//! Evidence collected on the TV. Audio InfoFrames are transport metadata.
//! They only count in combination with a fresh failure and a live clock.
use super::*;

pub(super) const PAIR_INTERVAL: u64 = 150_000;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(super) struct Link {
    pub(super) audio: u64,
    pub(super) video: u64,
    pub(super) generation: [u64; 4],
}
impl Link {
    pub(super) fn parse(s: &str, index: u8) -> Result<Self> {
        let prefix = format!("Port [{index}] : ISR TYPE[");
        let field = |key: &str| -> Result<u64> {
            let suffix = format!("] [{key}] = [");
            let mut it = s
                .lines()
                .filter_map(|l| l.trim().strip_prefix(&prefix)?.split_once(&suffix));
            let (n, v) = it.next().ok_or("HDMI event counter missing")?;
            check(
                it.next().is_none() && !n.is_empty() && n.bytes().all(|c| c.is_ascii_digit()),
                "ambiguous HDMI event counter",
            )?;
            v.strip_suffix(']')
                .and_then(|v| v.parse::<u32>().ok())
                .map(u64::from)
                .ok_or("invalid HDMI event counter")
        };
        Ok(Self {
            audio: field("PKTDEC_AUDIF_RCV_IRQ")?,
            video: field("PKTDEC_AVIIF_RCV_IRQ")?,
            generation: [
                field("AUD_FMT_CHG_IRQ")?,
                field("AUDCLK_OFF_CHG_IRQ")?,
                field("AUD_MUTE_IRQ")?,
                field("AUDPLL_LOCK_STABLE_CHG_IRQ")?,
            ],
        })
    }
    pub(super) fn read(port: usize) -> Result<Self> {
        let index = driver_index(port)?;
        Self::parse(&text(&format!("/proc/lg/hdmi20/port{index}/isr"))?, index)
    }
    pub(super) fn advances(self, next: Self, us: u64) -> bool {
        let limit = us / 1000 + 12;
        (60_000..=500_000).contains(&us)
            && self.generation == next.generation
            && [
                next.audio.checked_sub(self.audio),
                next.video.checked_sub(self.video),
            ]
            .iter()
            .all(|v| v.is_some_and(|n| (1..=limit).contains(&n)))
    }
}

pub(super) fn pid(s: &Snapshot) -> Result<u32> {
    service_pid(&s.services)
}
pub(super) fn service_pid(services: &Value) -> Result<u32> {
    services["extinput-integration.service"]
        .as_str()
        .and_then(|v| {
            v.lines()
                .find_map(|l| l.strip_prefix("MainPID=")?.parse::<u32>().ok())
        })
        .filter(|&v| v > 1)
        .ok_or("HDMI service PID")
}

pub(super) fn caller(line: &str) -> Option<(u32, u32)> {
    let (a, b) = line.split_once('(')?.1.split_once(')')?.0.split_once(':')?;
    Some((a.trim().parse().ok()?, b.trim().parse().ok()?))
}

/// Pair LG's latest unsupported-codec message with its failed Start on the
/// same task. A subsequent decoder operation from LG invalidates this pair.
pub(super) fn rejection_time(
    lines: &str,
    after: u64,
    end: u64,
    service: u32,
    slot: usize,
    code: u32,
) -> Option<u64> {
    latest_pair(lines, after, end, service, slot, code).filter(|&t| end - t <= 22_000_000)
}

// Read-only playback verification still needs the exact original pair and
// uninterrupted log coverage after the last write. Age governs permission
// to act, not the time spent watching an already running decoder.
pub(super) fn latest_pair(
    lines: &str,
    after: u64,
    end: u64,
    service: u32,
    slot: usize,
    code: u32,
) -> Option<u64> {
    if slot > 1 || !matches!(code, 48 | 51) || service <= 1 || end <= after {
        return None;
    }
    let mut reject = None;
    let mut pair = None;
    let mut covered = false;
    for l in lines.lines() {
        let Some(t) = crate::output::stamp(l) else {
            continue;
        };
        if t <= after {
            covered = true;
            continue;
        }
        if !l.contains("alsa_decoder_")
            || ![
                "alsa_decoder_codec",
                "alsa_decoder_start",
                "alsa_decoder_stop",
                "alsa_decoder_close",
                "alsa_decoder_connect",
                "alsa_decoder_disconnect",
            ]
            .iter()
            .any(|v| l.contains(v))
        {
            continue;
        }
        let task = caller(l)?;
        if task.0 != service {
            continue;
        }
        pair = None;
        if l.contains("alsa_decoder_start")
            && l.contains("codec is not set")
            && l.contains(&format!("index {slot} "))
        {
            if let Some((a, who)) = reject.take() {
                if task == who && t >= a && t - a < PAIR_INTERVAL && t <= end {
                    pair = Some(t);
                }
            }
        } else {
            reject = (l.contains("alsa_decoder_codec")
                && l.contains(&format!("codec {code} ("))
                && l.contains("is not supp"))
            .then_some((t, task));
        }
    }
    pair.filter(|_| covered)
}

pub(super) fn classify(f: &Frame) -> Option<Signal> {
    if !f.output(true) {
        return None;
    }
    first::hint(&f.hdmi)
}
pub(super) fn slot_for(
    f: &Frame,
    s: &Snapshot,
    port: usize,
    id: u64,
    sig: Signal,
) -> Option<usize> {
    let i = port.checked_sub(1)?;
    if s.front != port.to_string() || s.receiver["port"] == port || !s.enhanced {
        return None;
    }
    bound(f, port, id, sig, s.ports.get(i)?, &s.ports[0])
}
pub(super) fn stopped(f: &Frame, slot: usize) -> bool {
    f.decoders
        .get(slot)
        .is_some_and(|d| d[1..4] == ["0", "1", "UNKNOWN"])
}
pub(super) fn session(s: &Snapshot, port: usize, id: u64) -> Result<()> {
    let sink = s.receiver["port"].as_u64().ok_or("return socket")? as usize;
    check(
        s.enhanced
            && s.model == profile::TRIAL
            && s.db == [DB, profile::CHANGED]
            && s.front == port.to_string()
            && s.menu == ORDINARY
            && s.owner == 0
            && s.absent
            && owner()? == id
            && database()? == s.db
            && link_pair(port, sink)? == [1, 1]
            && empty_unchanged(s)?,
        "recovery session changed",
    )?;
    crate::device::standalone::recovery_route(port, s, id)?;
    check(
        owner()? == id && empty_unchanged(s)?,
        "recovery owner or cable changed",
    )
}
