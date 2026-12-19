use super::super::super::tests::{confirm, request};
use super::*;

const STOCK: &str = "2c0f7f07150750570600675400";
const WIDE: &str = "320f7f071507505706003d1ec05f7e07675400";
const NARROW: &str = "320f7f071507505706003d04c05f5401675400";

fn fixture(port: usize, off: usize, audio: &str, has_speaker: bool) -> Vec<u8> {
    let mut bytes = edid::fixture(port, off, audio);
    if !has_speaker {
        let c = &mut bytes[off..off + 128];
        c.copy_within(14..127, 10);
        c[123..127].fill(0);
        c[2] -= 4;
        c[127] = c[..127].iter().fold(0u8, |s, v| s.wrapping_sub(*v));
    }
    bytes
}

fn sample(port: usize, offset: usize) -> Capture {
    let t = request(port, port % 4 + 1, STOCK, WIDE, false);
    let ticket = Ticket {
        port,
        epoch: 99,
        attempt: 1,
    };
    Capture {
        profile: Hardware::C5,
        epoch: 99,
        before: t.before,
        after: t.after,
        call: Invocation {
            ticket,
            selector: 32,
            audio: WIDE.into(),
            speaker: "835f0000".into(),
        },
        assembled: Observation {
            ticket,
            image: edid::hex(&fixture(port, offset, WIDE, true)),
        },
        readback: None,
    }
}

#[test]
fn new_video_layout_and_timings_survive_without_a_saved_image() {
    for p in 1..=4 {
        for off in [128, 256] {
            let mut t = sample(p, off);
            let mut new = fixture(p, off, WIDE, true);
            new[24] = 42;
            new[127] = new[127].wrapping_sub(42);
            let mut expected = fixture(p, off, NARROW, true);
            expected[24] = 42;
            expected[127] = expected[127].wrapping_sub(42);
            t.assembled.image = edid::hex(&new);
            let v = run(&t).unwrap();
            assert_eq!(v["phase"], "assembled");
            assert_eq!(v["image"], edid::hex(&expected));
            t.readback = Some(Observation {
                ticket: t.call.ticket,
                image: t.assembled.image.clone(),
            });
            assert_eq!(run(&t), Err("driver readback mismatch"));
            t.readback.as_mut().unwrap().image = edid::hex(&expected);
            assert_eq!(run(&t).unwrap()["phase"], "readback_match");
        }
    }
}

#[test]
fn builtin_requires_the_observed_selector_and_output_confirmation() {
    let mut t = sample(1, 128);
    let raw = "320957071507505707013d1ec05f7e07670407";
    let base = "2c095707150750570701670407";
    let opt = request(1, 2, base, raw, true);
    t.before = opt.before;
    t.after = opt.after;
    t.call.audio.clear();
    t.call.speaker.clear();
    t.call.selector = 19;
    t.assembled.image = edid::hex(&fixture(1, 128, raw, false));
    assert_eq!(
        run(&t).unwrap()["image"],
        edid::hex(&fixture(1, 128, base, false))
    );
    confirm(&mut t.before, Route::Optical);
    t.after = t.before.clone();
    assert_eq!(run(&t).unwrap()["offer"], "core");
    t.call.selector = 9;
    assert_eq!(run(&t), Err("unexpected generated blocks"));
}

#[test]
fn only_known_blocks_and_the_same_generation_are_eligible() {
    for n in 0..13 {
        let mut t = sample(4, 128);
        match n {
            0 => t.assembled.ticket.attempt += 1,
            1 => t.assembled.ticket.port = 3,
            2 => t.assembled.image = edid::hex(&fixture(4, 128, STOCK, true)),
            3 => t.assembled.image = edid::hex(&fixture(4, 128, WIDE, false)),
            4 => t.assembled.image.replace_range(2..4, "00"),
            5 => t.profile = Hardware::Native,
            6 => t.profile = Hardware::Unknown,
            7 => t.epoch += 1,
            8 => t.after.services += 1,
            9 => t.call.audio = "01".repeat(20),
            10 => t.call.selector = 31,
            11 => t.call.speaker.clear(),
            _ => {
                let a = WIDE.replace("150750", "150751");
                t.before.control["sads"] = json!(a);
                t.before.info["edidInfo"][0]["SADs"] = json!(a);
                t.after = t.before.clone();
                t.assembled.image = edid::hex(&fixture(4, 128, &a, true));
                t.call.audio = a;
                assert_eq!(run(&t), Err("unmeasured C5 audio template"));
            }
        }
        assert!(run(&t).is_err());
    }
}

#[test]
fn tight_cta_keeps_the_current_timing_and_falls_back_in_order() {
    for (start, expected) in [(105, "core"), (109, "no_dts")] {
        let mut t = sample(4, 128);
        t.call.audio = STOCK.into();
        t.before.info["edidInfo"][0]["SADs"] = json!(STOCK);
        t.after = t.before.clone();
        let mut x = fixture(4, 128, STOCK, true);
        let b = &mut x[128..];
        b[2] = start as u8;
        b[27..start].copy_from_slice(&[0x41, 1].repeat((start - 27) / 2));
        b[start..start + 18].fill(2);
        b[127] = b[..127].iter().fold(0u8, |s, v| s.wrapping_sub(*v));
        t.assembled.image = edid::hex(&x);
        let v = run(&t).unwrap();
        assert_eq!(v["capacity_limited"], true);
        assert_eq!(v["offer"], expected);
        let cert = image(v["image"].as_str().unwrap()).unwrap();
        assert_eq!(edid::build(4, &cert, Offer::Stock).unwrap().1, x);
    }
}
