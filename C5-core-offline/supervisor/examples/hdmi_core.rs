//! Offline only. Read aligned, reordered C5-style HDMI bursts in big-endian
//! word order or use --hbr-slots to model 32-bit input slots before reordering.
//! Write big-endian legacy DTS bursts to a comparison file or pipe.
//! No hardware access or transport negotiation.
//!
//! Deliberately narrow input: 48 kHz, 512-sample normal cores plus a single
//! short-header extension beginning with synchronized lossless data. The
//! framing checks cannot authenticate audio content or validate a full decode.
#![forbid(unsafe_code)]

use std::io::{self, ErrorKind, IsTerminal, Read, Write};

const HBR: usize = 32_768;
const LEGACY: usize = 2_048;
const SYNC: [u8; 4] = [0xf8, 0x72, 0x4e, 0x1f];
const HD_PREFIX: [u8; 10] = [1, 0, 0, 0, 0, 0, 0, 0, 0xfe, 0xfe];

fn word(b: &[u8], off: usize) -> usize {
    u16::from_be_bytes([b[off], b[off + 1]]) as usize
}

fn crc16(bytes: &[u8]) -> u16 {
    let mut crc = 0xffff_u16;
    for &byte in bytes {
        crc ^= u16::from(byte) << 8;
        for _ in 0..8 {
            crc = if crc & 0x8000 != 0 {
                (crc << 1) ^ 0x1021
            } else {
                crc << 1
            };
        }
    }
    crc
}

fn core(b: &[u8; HBR]) -> Result<&[u8], &'static str> {
    if b[..4] != SYNC || word(b, 4) != 0x0411 || b[8..18] != HD_PREFIX {
        return Err("expected aligned type IV, subtype 4");
    }
    let end = 20 + word(b, 18);
    // The carrier length counts bytes after the preamble, including alignment.
    if !(20 + 96 + 14..=HBR).contains(&end) || word(b, 6) + 8 != end.next_multiple_of(16) {
        return Err("inconsistent HD lengths");
    }
    if b[end..].iter().any(|&v| v != 0) {
        return Err("nonempty burst padding");
    }
    let frame = &b[20..end];
    if frame[..4] != [0x7f, 0xfe, 0x80, 0x01] || frame[4] & 0xfc != 0xfc {
        return Err("missing normal 16-bit core");
    }
    let blocks = ((word(frame, 4) >> 2) & 0x7f) + 1;
    if blocks != 16 || (frame[8] >> 2) & 15 != 13 || frame[9] & 16 != 0 {
        return Err("unsupported core duration, sample rate or header");
    }
    // This profile does not claim to validate optional core CRCs.
    if frame[4] & 2 != 0 {
        return Err("core CRC layout outside tested profile");
    }
    let size = (((usize::from(frame[5]) & 3) << 12) | (word(frame, 6) >> 4)) + 1;
    if !(96..=LEGACY - 8).contains(&size) || size & 3 != 0 || size + 14 > frame.len() {
        return Err("core does not fit or lacks a following extension");
    }
    let (base, ex) = frame.split_at(size);
    // Do not search for a sync word inside compressed audio.
    if ex[..4] != [0x64, 0x58, 0x20, 0x25] || ex[5] & 0xe0 != 0 {
        return Err("expected extension substream 0 with short lengths");
    }
    let header = ((word(ex, 5) >> 5) & 0xff) + 1;
    let total = (((word(ex, 6) & 0x1fff) << 3) | usize::from(ex[8] >> 5)) + 1;
    if total != ex.len() || header < 11 || header + 4 > total {
        return Err("inconsistent extension lengths");
    }
    if crc16(&ex[5..header]) != 0 || ex[header..header + 4] != [0x41, 0xa2, 0x95, 0x47] {
        return Err("invalid extension header CRC or missing lossless sync");
    }
    Ok(base)
}

fn repack(b: &[u8; HBR]) -> Result<[u8; LEGACY], &'static str> {
    let payload = core(b)?;
    let mut out = [0; LEGACY];
    out[..4].copy_from_slice(&SYNC);
    out[5] = 0x0b;
    // DTS type I counts bits, unlike the HD wrapper.
    out[6..8].copy_from_slice(&((payload.len() * 8) as u16).to_be_bytes());
    out[8..8 + payload.len()].copy_from_slice(payload);
    Ok(out)
}

#[derive(Clone, Copy)]
enum Input {
    Reordered,
    HbrSlots,
}

fn read_burst(reader: &mut impl Read, layout: Input, burst: &mut [u8; HBR]) -> io::Result<bool> {
    let mut first = [0];
    if reader.read(&mut first)? == 0 {
        return Ok(false);
    }
    match layout {
        Input::Reordered => {
            burst[0] = first[0];
            reader.read_exact(&mut burst[1..])?;
        }
        Input::HbrSlots => {
            // Model the 4x path's load sequence. For each eight-slot group
            // collect offsets 3,2,7,6,...,31,30. Ignore all lower halfwords.
            let mut slots = [0; 4096];
            slots[0] = first[0];
            let mut skip = 1;
            for block in burst.chunks_exact_mut(slots.len() / 2) {
                reader.read_exact(&mut slots[skip..])?;
                skip = 0;
                let words = block.as_chunks_mut::<2>().0;
                for (word, slot) in words.iter_mut().zip(slots.as_chunks::<4>().0) {
                    *word = [slot[3], slot[2]];
                }
            }
        }
    }
    Ok(true)
}

fn convert(mut reader: impl Read, mut writer: impl Write, layout: Input) -> io::Result<()> {
    let mut burst = [0; HBR];
    let mut done = false;
    loop {
        // A clean EOF is legal only between complete bursts. A bad burst
        // terminates the session. No hunting for sync or retaining old bytes.
        if !read_burst(&mut reader, layout, &mut burst)? {
            return if done {
                writer.flush()
            } else {
                Err(ErrorKind::UnexpectedEof.into())
            };
        }
        let output = repack(&burst).map_err(|s| io::Error::new(ErrorKind::InvalidData, s))?;
        writer.write_all(&output)?;
        done = true;
    }
}

fn main() -> io::Result<()> {
    if io::stdin().is_terminal() || io::stdout().is_terminal() {
        return Err(io::Error::new(
            ErrorKind::InvalidInput,
            "use binary files or pipes",
        ));
    }
    let mut args = std::env::args_os().skip(1);
    let layout = match (args.next(), args.next()) {
        (None, None) => Input::Reordered,
        (Some(arg), None) if arg == "--hbr-slots" => Input::HbrSlots,
        _ => {
            return Err(io::Error::new(
                ErrorKind::InvalidInput,
                "expected only optional --hbr-slots",
            ))
        }
    };
    convert(io::stdin().lock(), io::stdout().lock(), layout)
}

#[cfg(test)]
mod tests {
    use super::*;

    // Structural fixture only. Actual bitstreams are checked outside the crate.
    fn fixture(size: usize) -> [u8; HBR] {
        let mut b = [0; HBR];
        b[..4].copy_from_slice(&SYNC);
        b[4..6].copy_from_slice(&0x0411_u16.to_be_bytes());
        let len = size + 48;
        let pd = (len + 20).next_multiple_of(16) - 8;
        b[6..8].copy_from_slice(&(pd as u16).to_be_bytes());
        b[8..18].copy_from_slice(&HD_PREFIX);
        b[18..20].copy_from_slice(&(len as u16).to_be_bytes());
        b[20..26].copy_from_slice(&[0x7f, 0xfe, 0x80, 1, 0xfc, 0x3c]);
        let code = ((size - 1) << 4) as u16;
        b[26..28].copy_from_slice(&code.to_be_bytes());
        b[28] = 13 << 2;
        b[20 + size - 1] = 42;
        let ex = &mut b[20 + size..];
        ex[..9].copy_from_slice(&[0x64, 0x58, 0x20, 0x25, 0, 3, 0xe0, 5, 0xe0]);
        let checksum = crc16(&ex[5..30]);
        ex[30..32].copy_from_slice(&checksum.to_be_bytes());
        ex[32..36].copy_from_slice(&[0x41, 0xa2, 0x95, 0x47]);
        b
    }

    #[test]
    fn type_one_bit_count_padding_and_payload() {
        for n in [96, 1024, 2012, 2040] {
            let mut b = fixture(n);
            b[40..44].copy_from_slice(&[0x64, 0x58, 0x20, 0x25]);
            let out = repack(&b).unwrap();
            assert_eq!(&out[..4], &SYNC);
            assert_eq!(word(&out, 4), 11);
            assert_eq!(word(&out, 6), n * 8);
            assert_eq!(&out[8..8 + n], &b[20..20 + n]);
            assert!(out[8 + n..].iter().all(|v| *v == 0));
        }
    }

    #[test]
    fn unsupported_or_inconsistent_bursts_fail_closed() {
        for n in [92, 1010, 2044] {
            assert!(repack(&fixture(n)).is_err());
        }
        for (at, bit) in [
            (0, 1),
            (4, 1),
            (5, 1),
            (6, 1),
            (7, 2),
            (8, 1),
            (19, 1),
            (20, 1),
            (24, 2),
            (24, 4),
            (25, 8),
            (26, 2),
            (28, 4),
            (29, 16),
            (1044, 1),
            (1049, 32),
            (1051, 1),
            (1075, 1),
            (1076, 1),
            (HBR - 1, 1),
        ] {
            let mut b = fixture(1024);
            b[at] ^= bit;
            assert!(repack(&b).is_err(), "offset {at}");
        }
    }

    #[test]
    fn upper_halfwords_only_and_no_partial_slots() {
        let burst = fixture(2012);
        let mut slots = Vec::new();
        for (i, pair) in burst.as_chunks::<2>().0.iter().enumerate() {
            slots.extend_from_slice(&(i as u16).to_le_bytes());
            slots.extend_from_slice(&[pair[1], pair[0]]);
        }
        for at in [1, 2, 3, 4, 31, 32, 4095, 4096, 4097, slots.len() - 1] {
            let mut out = vec![];
            assert!(convert(&slots[..at], &mut out, Input::HbrSlots).is_err());
            assert!(out.is_empty());
            convert(slots[..at].chain(&slots[at..]), &mut out, Input::HbrSlots).unwrap();
            assert_eq!(out, repack(&burst).unwrap());
        }
    }

    #[test]
    fn truncation_never_emits_a_partial_burst() {
        let good = fixture(2012);
        for len in [0, 1, 8, 19, 100, 2048, HBR - 1] {
            let mut out = vec![];
            assert!(convert(&good[..len], &mut out, Input::Reordered).is_err());
            assert!(out.is_empty());
        }
        let mut out = vec![];
        let mut input = good.to_vec();
        input.extend_from_slice(&good[..HBR - 1]);
        assert!(convert(input.as_slice(), &mut out, Input::Reordered).is_err());
        assert_eq!(out, repack(&good).unwrap());
    }

    #[test]
    fn no_resync_across_a_bad_period_or_after_a_route_reset() {
        let good = fixture(1024);
        let mut data = good.to_vec();
        data.extend_from_slice(&[0; HBR]);
        data.extend_from_slice(&good);
        let mut out = vec![];
        assert!(convert(data.as_slice(), &mut out, Input::Reordered).is_err());
        assert_eq!(out, repack(&good).unwrap());
        out.clear();
        assert!(convert(&good[1..], &mut out, Input::Reordered).is_err());
        assert!(out.is_empty());
        convert(good.as_slice(), &mut out, Input::Reordered).unwrap();
        assert_eq!(out, repack(&good).unwrap());
    }

    #[test]
    fn arbitrary_fragmentation_keeps_periods_separate() {
        let a = fixture(2012);
        let b = fixture(1024);
        for at in [1, 4, 7, 8, 19, 20, 31, 1024, 2048, HBR - 1] {
            let reader = a[..at].chain(&a[at..]).chain(b.as_slice());
            let mut out = vec![];
            convert(reader, &mut out, Input::Reordered).unwrap();
            assert_eq!(&out[..LEGACY], &repack(&a).unwrap());
            assert_eq!(&out[LEGACY..], &repack(&b).unwrap());
        }
    }
}
