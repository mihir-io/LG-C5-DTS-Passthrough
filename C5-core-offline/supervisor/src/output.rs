use crate::{check, Result};

pub(crate) fn stamp(line: &str) -> Option<u64> {
    let (s, us) = line
        .strip_prefix('[')?
        .split_once(']')?
        .0
        .trim()
        .split_once('.')?;
    if us.len() != 6 {
        return None;
    }
    s.parse::<u64>()
        .ok()?
        .checked_mul(1_000_000)?
        .checked_add(us.parse::<u64>().ok()?)
}

// A decoder name, even with a valid carrier, is not an output callback.
pub fn verify(
    lines: &[String],
    start: u64,
    end: u64,
    codec: &str,
    slot: usize,
    earc: bool,
) -> Result<u64> {
    let (ch, hz, event, decoder, label) = match codec {
        "DTS" => ("2", "48000", 5, 48, "???"),
        "DTS_HD" | "DTS_HD_HRA" if earc => ("8", "192000", 7, 51, "???"),
        "PCM" => ("2", "48000", 0, 0, "pcm"),
        _ => return Err("unsupported output"),
    };
    check(
        slot <= 1 && lines.len() <= 1024 && start < end,
        "invalid output scope",
    )?;
    let mut accept = None;
    let mut format = None;
    let mut callback = None;
    for line in lines {
        let Some(at) = stamp(line) else { continue };
        if at <= start || at > end {
            continue;
        }
        if line.contains("hd status codec=") && line.ends_with(": accepted") {
            check(
                event != 0
                    && accept.is_none()
                    && line.contains(&format!("codec={event} output-type=3 matched={slot} "))
                    && line.contains(&format!("adec{slot}-codec={decoder} started=1"))
                    && line.ends_with(&format!("decoder={slot}: accepted")),
                "unrelated or duplicate acceptance",
            )?;
            accept = Some(at);
        }
        if line.contains("eARC Output Format :") {
            format = line
                .ends_with(&format!("eARC Output Format : 1, {hz}"))
                .then_some(at);
        }
        if line.contains("_cb_output_status") && line.contains(" ARC ") {
            let tail = line
                .split_once(" ARC ")
                .ok_or("callback")?
                .1
                .trim_end_matches('.');
            let words: Vec<_> = tail.split_whitespace().collect();
            callback = (words.len() == 7
                && words[..3] == [label, ch, "ch"]
                && words[3].parse::<u32>().is_ok()
                && words[4..] == ["acmod", hz, "Hz"])
            .then_some(at);
        }
    }
    let cb = callback.ok_or("missing matching output")?;
    if event != 0 {
        let accepted = accept.ok_or("no codec acceptance")?;
        check(
            cb >= accepted && cb - accepted < if earc { 800_000 } else { 100_000 },
            "late status",
        )?;
        if earc {
            let when = format.ok_or("missing eARC format")?;
            check(
                when >= accepted && cb >= when && cb - when < 12_000,
                "channel mismatch",
            )?;
        }
    }
    Ok(cb)
}
