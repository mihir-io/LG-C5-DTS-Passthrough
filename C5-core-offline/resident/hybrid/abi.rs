// SPDX-License-Identifier: GPL-2.0-only
//! Separate C ABI for the offline harness. The policy crate forbids unsafe
//! code. This crate allows only the export attributes on six named symbols.
#![no_std]
#![deny(unsafe_code, improper_ctypes_definitions)]

use c5_policy as policy;
use policy::Decoder;

// SAFETY: The test executable reserves the c5_audio_v1_ namespace for this
// object. Each symbol has one definition, checked against abi.h at link/test
// time. All arguments and results are integers with every bit pattern valid.
macro_rules! export {
    ($name:ident ($($arg:ident : $ty:ty),*) -> $ret:ty $body:block) => {
        #[allow(unsafe_code)]
        #[unsafe(no_mangle)]
        pub extern "C" fn $name($($arg: $ty),*) -> $ret {
            #[forbid(unsafe_code)]
            let result = $body;
            result
        }
    };
}

export!(c5_audio_v1_slot(word: u32) -> u32 {
    policy::slot(word)
});
export!(c5_audio_v1_route(index: u64, mask: u32, codec: u32, open: u8, started: u8) -> u32 {
    policy::route(index, mask, codec, open, started)
});
export!(c5_audio_v1_status(event: u32, output: u32, word: u32, ac: u32, bc: u32, a: u8, b: u8) -> i32 {
    policy::status(event, output, word, Decoder {codec: ac, started: a}, Decoder {codec: bc, started: b})
});
export!(c5_audio_v1_unmute(input: u64, port: u64, mute: u64, word: u32, codec: u32, open: u8, started: u8) -> i32 {
    i32::from(policy::unmute(input, port, mute, word, codec, open, started))
});
export!(c5_audio_v1_start(index: u64, codec: u32, open: u8, input_codec: u64) -> i32 {
    i32::from(policy::start(index, codec, open, input_codec))
});
export!(c5_audio_v1_property(kind: u32, hz: u32, mode_property: i32, original: u32) -> u32 {
    policy::property(kind, hz, mode_property, original)
});
