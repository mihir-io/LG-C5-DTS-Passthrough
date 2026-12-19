// SPDX-License-Identifier: GPL-2.0-only
//! C5 audio decisions for an immutable snapshot. No pointers, locks or I/O.
//! Compared with resident/c5_output.h and the pinned earc_probe.h by check.c.
#![no_std]
#![forbid(unsafe_code)]

const CORE: u32 = 48;
const HD: u32 = 51;
const HDMI_MASK: u32 = 0x20;
const OPTICAL_MASK: u32 = 0x02;
const HDMI_OUTPUT: u32 = 3;
const OPTICAL_OUTPUT: u32 = 2;
const NO_DECODER: u32 = 2;
const RETIRED: u32 = 3;

/// The route word is the driver's existing snapshot. Never treat a retired
/// or unknown owner as the pre-match state.
#[derive(Clone, Copy)]
enum Route {
    Hdmi(u32),
    Optical(u32),
    Initial,
    Retired,
}

impl Route {
    #[inline(always)]
    fn from_word(word: u32) -> Self {
        match word {
            0 | 1 => Self::Hdmi(word),
            NO_DECODER => Self::Initial,
            4 | 5 => Self::Optical(word & 1),
            _ => Self::Retired,
        }
    }
}

#[inline(always)]
pub fn slot(word: u32) -> u32 {
    match Route::from_word(word) {
        Route::Hdmi(n) | Route::Optical(n) => n,
        Route::Initial | Route::Retired => NO_DECODER,
    }
}

#[inline(always)]
pub fn route(index: u64, mask: u32, codec: u32, open: u8, started: u8) -> u32 {
    if index > 1 || open != 1 || started != 1 {
        return RETIRED;
    }
    match (mask, codec) {
        (HDMI_MASK, CORE | HD) => index as u32,
        (OPTICAL_MASK, CORE) => 4 | index as u32,
        _ => RETIRED,
    }
}

#[derive(Clone, Copy)]
pub struct Decoder {
    pub codec: u32,
    pub started: u8,
}

impl Decoder {
    #[inline(always)]
    fn matches(self, event: u32) -> bool {
        self.started == 1 && matches!((event, self.codec), (5, CORE) | (7, HD))
    }
}

/// Return a slot number or -1 to leave the event alone. The source of
/// these observations must establish their lifetime and coherence in C.
#[inline(always)]
pub fn status(event: u32, output: u32, word: u32, a: Decoder, b: Decoder) -> i32 {
    let owner = match (Route::from_word(word), output) {
        (Route::Initial, HDMI_OUTPUT) => {
            return if a.matches(event) {
                0
            } else if b.matches(event) {
                1
            } else {
                -1
            };
        }
        (Route::Hdmi(n), HDMI_OUTPUT) => n,
        (Route::Optical(n), OPTICAL_OUTPUT) if event == 5 => n,
        _ => return -1,
    };
    let current = if owner == 0 { a } else { b };
    if current.matches(event) {
        owner as i32
    } else {
        -1
    }
}

#[inline(always)]
pub fn unmute(
    input: u64,
    port: u64,
    mute: u64,
    word: u32,
    codec: u32,
    open: u8,
    started: u8,
) -> bool {
    if input != 1 || mute != 1 || open != 1 || started != 1 {
        return false;
    }
    match Route::from_word(word) {
        Route::Hdmi(n) => port == u64::from(n) && matches!(codec, CORE | HD),
        Route::Optical(n) => port == u64::from(n) && codec == CORE,
        _ => false,
    }
}

#[inline(always)]
pub fn start(index: u64, codec: u32, open: u8, input_codec: u64) -> bool {
    index <= 1 && open == 1 && input_codec == 1 && matches!(codec, CORE | HD)
}

#[inline(always)]
pub fn property(kind: u32, hz: u32, mode_property: i32, original: u32) -> u32 {
    let (codec, mode) = match kind {
        4 => (5, 1),
        1004 => (5, 6),
        202 => (6, 4),
        1202 => (6, 7),
        203 | 1203 => (
            if hz >= 192_000 { 6 } else { 5 },
            if kind == 203 { 5 } else { 8 },
        ),
        _ => return original,
    };
    match (mode_property != 0, original) {
        (true, 1) => mode,
        (false, 0) => codec,
        _ => original,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const STARTED: Decoder = Decoder {
        codec: CORE,
        started: 1,
    };
    const MASTER: Decoder = Decoder {
        codec: HD,
        started: 1,
    };

    #[test]
    fn provisional_ownership_is_hdmi_only() {
        assert_eq!(status(5, 3, 2, STARTED, STARTED), 0);
        assert_eq!(status(7, 3, 2, STARTED, MASTER), 1);
        assert_eq!(status(5, 2, 2, STARTED, STARTED), -1);
        assert_eq!(status(7, 3, 3, STARTED, MASTER), -1);
        assert_eq!(status(5, 3, u32::MAX, STARTED, MASTER), -1);
    }

    #[test]
    fn stale_output_or_other_decoder_cannot_take_over() {
        let first = route(1, HDMI_MASK, HD, 1, 1);
        let next = route(0, OPTICAL_MASK, CORE, 1, 1);
        assert_eq!(status(7, 3, first, STARTED, MASTER), 1);
        assert_eq!(status(5, 3, first, STARTED, MASTER), -1);
        assert_eq!(status(7, 3, next, STARTED, MASTER), -1);
        assert_eq!(status(5, 2, next, STARTED, MASTER), 0);
        assert!(!unmute(1, 1, 1, next, HD, 1, 1));
        assert!(!unmute(1, 0, 1, next, HD, 1, 1));
    }

    #[test]
    fn invalid_values_are_not_truncated() {
        assert_eq!(route(1 << 32, HDMI_MASK, CORE, 1, 1), RETIRED);
        assert_eq!(route(1, HDMI_MASK | OPTICAL_MASK, CORE, 1, 1), RETIRED);
        assert!(!start(0, CORE, 2, 1));
        assert!(!start(0, CORE, 1, (1 << 32) | 1));
        assert!(!unmute(1, 1 << 32, 1, 0, CORE, 1, 1));
        assert_eq!(slot(u32::MAX), NO_DECODER);
    }

    #[test]
    fn property_threshold_and_preservation() {
        assert_eq!(property(203, 191_999, 0, 0), 5);
        assert_eq!(property(203, 192_000, 0, 0), 6);
        assert_eq!(property(1203, 192_000, 1, 1), 8);
        assert_eq!(property(202, 192_000, 1, 9), 9);
        assert_eq!(property(u32::MAX, 192_000, 0, 0), 0);
    }
}
