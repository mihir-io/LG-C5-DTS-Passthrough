//! Receiver facts only. No knowledge of LG port numbering, profile tables,
//! source-facing defaults or device control. Keep each CTA SAD independent.
use super::{check, Result, Value};

const CORE: u8 = 7;
const HD: u8 = 11;
const KHZ48: u8 = 1 << 2;
const KHZ192: u8 = 1 << 6;
const MAX_SADS: usize = 64;

#[derive(Clone, Copy, Default, Debug, PartialEq, Eq, serde::Serialize)]
pub(super) struct Receiver {
    pub core_48: bool,
    pub hd_present: bool,
    pub x_p1_reported: bool,
    // Subset of a single qualifying receiver descriptor. Never union
    // channel/rate/feature combinations from separate descriptors.
    pub ma_rates: Option<u8>,
    // Historical C5 control only. A different receiver can still qualify.
    pub measured_pair: bool,
}

impl Receiver {
    pub fn parse(rows: &Value) -> Result<Self> {
        let rows = rows.as_array().ok_or("receiver capabilities unavailable")?;
        check(rows.len() <= MAX_SADS, "too many receiver descriptors")?;
        let mut result = Self::default();
        let mut measured = true;
        for row in rows {
            let h = row["hexSAD"].as_str().ok_or("receiver SAD missing")?;
            check(
                h.len() == 6 && h.bytes().all(|b| b.is_ascii_hexdigit()),
                "receiver SAD hex",
            )?;
            let byte = |a| u8::from_str_radix(&h[a..a + 2], 16).map_err(|_| "receiver SAD hex");
            let sad = [byte(0)?, byte(2)?, byte(4)?];
            let [tag, rates, detail] = sad;
            let code = tag >> 3;
            let channels = (tag & 7) + 1;
            check(
                (1..=15).contains(&code) && (1..=127).contains(&rates),
                "receiver SAD",
            )?;
            match code {
                CORE => {
                    // 5.1 core at 48 kHz and 1536 kbit/s in 8 kbit/s units.
                    result.core_48 |= channels >= 6 && rates & KHZ48 != 0 && detail >= 192;
                    measured &= sad == [0x3e, 0x1f, 0xc0];
                }
                HD => {
                    result.hd_present = true;
                    measured &= sad == [0x5f, 0x54, 0x01];
                    // Conservative interoperability policy for the tested MA
                    // path. Only the low three LG flags are understood.
                    if detail & !7 != 0 {
                        continue;
                    }
                    result.x_p1_reported |= detail & 2 != 0;
                    if channels == 8
                        && detail & 1 != 0
                        && (rates & (KHZ48 | KHZ192)) == (KHZ48 | KHZ192)
                    {
                        // Only 0x44 or 0x54 can result. Prefer a descriptor
                        // that also lists 96 kHz, independent of list order.
                        result.ma_rates = result.ma_rates.max(Some(rates & 0x54));
                    }
                }
                _ => {}
            }
        }
        result.measured_pair = measured && result.core_48 && result.ma_rates.is_some();
        Ok(result)
    }
}

#[cfg(test)]
mod tests;
