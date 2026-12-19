//! Rebuild only the audio data block. A predicted digest is useful even
//! when the two upstream LG caches still describe the unmodified profile.
use super::*;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(super) enum Offer {
    Stock,
    Core,
    // LG's measured legacy translation, retained for exact comparisons.
    Hd,
    // New proposals use only the intersection with the receiver.
    LimitedHd(u8),
}

impl Offer {
    fn pair(self) -> (Option<[u8; 3]>, Option<[u8; 3]>) {
        let core = Some([0x3d, 0x04, 0xc0]);
        match self {
            Self::Stock => (None, None),
            Self::Core => (core, None),
            Self::Hd => (Some([0x3d, 0x1e, 0xc0]), Some([0x5f, 0x7e, 7])),
            Self::LimitedHd(rates) => (core, Some([0x5f, rates, 1])),
        }
    }
}

struct Layout<'a> {
    extension: usize,
    start: usize,
    end: usize,
    timing: usize,
    used: usize,
    speaker: &'a [u8],
}

fn parse(data: &[u8], port: usize) -> Result<Layout<'_>> {
    check(
        (1..=4).contains(&port)
            && matches!(data.len(), 256 | 512)
            && data.starts_with(&[0, 255, 255, 255, 255, 255, 255, 0])
            && (usize::from(data[126]) + 1) * 128 == data.len(),
        "EDID identity",
    )?;
    let mut extension = None;
    for (n, b) in data.as_chunks::<128>().0.iter().enumerate() {
        check(sum(b) == 0, "EDID checksum")?;
        if n != 0 && b[0] == 2 {
            check(extension.replace(n * 128).is_none(), "multiple CTA blocks")?;
        }
    }
    let extension = extension.ok_or("missing CTA")?;
    let b = &data[extension..extension + 128];
    let timing = usize::from(b[2]);
    check(
        b[1] == 3 && (5..=127).contains(&timing),
        "CTA revision or offset",
    )?;
    let (mut audio, mut address, mut speaker) = (None, false, &[][..]);
    let mut i = 4;
    while i < timing {
        let next = i + 1 + usize::from(b[i] & 31);
        check(next <= timing && next > i + 1, "CTA block length")?;
        let v = &b[i..next];
        match b[i] >> 5 {
            1 => check(audio.replace((i, next)).is_none(), "duplicate CTA audio")?,
            3 if v[1..].starts_with(&[3, 12, 0]) => {
                check(
                    !address && v.len() >= 6 && v[4] == (port as u8) << 4 && v[5] == 0,
                    "physical HDMI address",
                )?;
                address = true;
            }
            4 => {
                check(speaker.is_empty() && v.len() == 4, "speaker block")?;
                speaker = v;
            }
            _ => (),
        }
        i = next;
    }
    check(address, "absent HDMI physical address")?;
    let (start, end) = audio.ok_or("missing CTA audio")?;
    // The original HDMI 4 capture includes an 18-byte detailed timing.
    // Never truncate it or absorb nonzero trailing data as free space.
    while i + 18 <= 127 && (b[i] != 0 || b[i + 1] != 0) {
        i += 18;
    }
    // Count detailed timings in the base block too. The C5 sets the
    // native count to one even when the CTA tail is entirely padding.
    let base_timings = data[54..126]
        .as_chunks::<18>()
        .0
        .iter()
        .filter(|d| d[0] != 0 || d[1] != 0)
        .count();
    check(
        b[i..127].iter().all(|&v| v == 0)
            && usize::from(b[3] & 15) <= base_timings + (i - timing) / 18,
        "unknown CTA timing data",
    )?;
    Ok(Layout {
        extension,
        start,
        end,
        timing,
        used: i,
        speaker,
    })
}
fn sum(x: &[u8]) -> u8 {
    x.iter().fold(0u8, |a, b| a.wrapping_add(*b))
}
fn descriptors(v: &[u8]) -> Result<&[[u8; 3]]> {
    check(
        (4..=19).contains(&v.len()) && v[0] as usize == 31 + v.len() && v.len() % 3 == 1,
        "C5 audio length",
    )?;
    let items = v[1..].as_chunks::<3>().0;
    let mut seen = 0u16;
    for &[format, rates, _] in items {
        let code = format >> 3;
        check(
            (1..=14).contains(&code) && (1..=127).contains(&rates) && seen & (1 << code) == 0,
            "ambiguous SAD",
        )?;
        seen |= 1 << code;
    }
    check(seen & 2 != 0, "no PCM descriptor")?;
    Ok(items)
}

fn replace_into(data: &[u8], layout: &Layout<'_>, audio: &[u8], result: &mut [u8]) -> Result<()> {
    check(result.len() == data.len(), "EDID buffer size")?;
    let l = layout;
    let src = &data[l.extension..l.extension + 128];
    let end = l.start + audio.len();
    let used = end + (l.used - l.end);
    check(used <= 127, "CTA full")?;
    result.copy_from_slice(data);
    let dst = &mut result[l.extension..l.extension + 128];
    dst[l.start..end].copy_from_slice(audio);
    dst[end..used].copy_from_slice(&src[l.end..l.used]);
    dst[used..127].fill(0);
    dst[2] = (end + l.timing - l.end) as u8;
    dst[127] = sum(&dst[..127]).wrapping_neg();
    Ok(())
}

fn replace(data: &[u8], layout: &Layout<'_>, audio: &[u8]) -> Result<Vec<u8>> {
    let mut result = vec![0; data.len()];
    replace_into(data, layout, audio, &mut result)?;
    Ok(result)
}

#[derive(Debug, PartialEq, Eq, Clone, serde::Serialize)]
pub(super) struct Edit {
    pub original: String,
    pub target: String,
    pub before: String,
    pub after: String,
    pub speaker: String,
}
impl Edit {
    pub fn unchanged(&self) -> bool {
        self.original == self.target && self.before == self.after
    }
}

// LG can put the same descriptors in a different order after a handshake.
// Compare complete SADs, including their rate and channel constraints. A
// core-only output must never accept a second, HD descriptor.
fn matches_offer(items: &[[u8; 3]], offer: Offer) -> bool {
    let sad = |code| items.iter().find(|s| s[0] >> 3 == code).copied();
    (sad(7), sad(11)) == offer.pair()
}

fn limited_offer(items: &[[u8; 3]]) -> Option<Offer> {
    [0x44, 0x54]
        .map(Offer::LimitedHd)
        .into_iter()
        .find(|o| matches_offer(items, *o))
}

/// What the selected input actually advertises, even while the controller
/// has no authority to plan a replacement (missing sink, PCM, stale cache).
#[derive(Clone, Copy, Debug, Eq, PartialEq, serde::Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Advertised {
    NoDts,
    Core,
    CoreAndHd,
    LimitedHd,
    OtherCore,
    OtherHd,
    Unknown,
}

pub(super) fn advertised(port: usize, data: &[u8]) -> Result<Advertised> {
    let l = parse(data, port)?;
    advertised_audio(&data[l.extension + l.start..l.extension + l.end])
}

pub(super) fn advertised_audio(audio: &[u8]) -> Result<Advertised> {
    let items = descriptors(audio)?;
    Ok(if matches_offer(items, Offer::Hd) {
        Advertised::CoreAndHd
    } else if matches_offer(items, Offer::Core) {
        Advertised::Core
    } else if limited_offer(items).is_some() {
        Advertised::LimitedHd
    } else if items.iter().any(|s| s[0] >> 3 == 11) {
        Advertised::OtherHd
    } else if items.iter().any(|s| s[0] >> 3 == 7) {
        Advertised::OtherCore
    } else {
        Advertised::NoDts
    })
}

pub(super) fn hex(data: &[u8]) -> String {
    use std::fmt::Write;
    data.iter()
        .fold(String::with_capacity(2 * data.len()), |mut s, b| {
            write!(&mut s, "{b:02x}").expect("format into string");
            s
        })
}

pub(super) fn plan(port: usize, data: &[u8], offer: Offer) -> Result<Edit> {
    build(port, data, offer).map(|(edit, _)| edit)
}

pub(super) fn audio_for(original: &[u8], offer: Offer) -> Result<Vec<u8>> {
    if let Offer::LimitedHd(rates) = offer {
        check(matches!(rates, 0x44 | 0x54), "unknown HD rate subset")?;
    }
    let entries = descriptors(original)?;
    if matches_offer(entries, offer) {
        return Ok(original.to_vec());
    }
    let mut target = vec![0];
    let add = |v: &mut Vec<u8>| {
        let (core, hd) = offer.pair();
        for sad in [core, hd].into_iter().flatten() {
            v.extend_from_slice(&sad);
        }
    };
    let mut inserted = false;
    for sad in entries {
        match sad[0] >> 3 {
            7 | 11 => continue,
            12 => {
                add(&mut target);
                inserted = true;
            }
            _ => (),
        }
        target.extend_from_slice(sad);
    }
    if !inserted {
        add(&mut target);
    }
    target[0] = 31 + target.len() as u8;
    check(
        matches_offer(descriptors(&target)?, offer),
        "wrong generated offer",
    )?;
    Ok(target)
}

// Take the bytes LG has just assembled. Validate the exact audio inputs,
// preserve the rest and verify reversibility with fixed-size scratch space.
// Never modify the incoming buffer, even if the candidate fails a check.
pub(super) fn stage(
    port: usize,
    data: &[u8],
    audio: &[u8],
    speaker: &[u8],
    target: &[u8],
    dst: &mut [u8],
) -> Result<()> {
    let l = parse(data, port)?;
    check(
        l.speaker == speaker && &data[l.extension + l.start..l.extension + l.end] == audio,
        "unexpected generated blocks",
    )?;
    descriptors(audio)?;
    descriptors(target)?;
    replace_into(data, &l, target, dst)?;
    let c = parse(dst, port)?;
    check(
        c.speaker == speaker && &dst[c.extension + c.start..c.extension + c.end] == target,
        "assembled block mismatch",
    )?;
    let mut back = [0u8; 512];
    replace_into(dst, &c, audio, &mut back[..data.len()])?;
    check(&back[..data.len()] == data, "EDID round trip")
}

pub(super) fn build(port: usize, data: &[u8], offer: Offer) -> Result<(Edit, Vec<u8>)> {
    let l = parse(data, port)?;
    let original = &data[l.extension + l.start..l.extension + l.end];
    let target = audio_for(original, offer)?;
    let changed = replace(data, &l, &target)?;
    let c = parse(&changed, port)?;
    check(
        changed[c.extension + c.start..c.extension + c.end] == target
            && replace(&changed, &c, original)? == data,
        "EDID round trip",
    )?;
    Ok((
        Edit {
            original: hex(original),
            target: hex(&target),
            before: sha(data),
            after: sha(&changed),
            speaker: hex(l.speaker),
        },
        changed,
    ))
}

mod restore;
pub(super) use restore::replay as restore_replay;

pub(super) fn cases<T: serde::de::DeserializeOwned>() -> Result<Vec<T>> {
    use std::io::Read;
    let mut raw = Vec::new();
    std::io::stdin()
        .take(65537)
        .read_to_end(&mut raw)
        .map_err(|_| "profile input")?;
    check(raw.len() <= 65536, "profile input size")?;
    let cases: Vec<T> = serde_json::from_slice(&raw).map_err(|_| "profile cases")?;
    check((1..=48).contains(&cases.len()), "profile count")?;
    Ok(cases)
}

/// Offline only. Accept one bounded set of captured EDIDs without any I/O
/// to the device, even if invoked on a TV.
pub(in crate::device) fn replay() -> Result<()> {
    #[derive(serde::Deserialize)]
    #[serde(deny_unknown_fields)]
    struct Case {
        port: usize,
        data: String,
        hd: bool,
    }
    let edits = cases::<Case>()?
        .into_iter()
        .map(|c| {
            plan(
                c.port,
                &decode(&c.data)?,
                if c.hd { Offer::Hd } else { Offer::Core },
            )
        })
        .collect::<Result<Vec<_>>>()?;
    report(&json!(edits))
}

#[cfg(test)]
mod tests;
#[cfg(test)]
pub(super) use tests::fixture;
