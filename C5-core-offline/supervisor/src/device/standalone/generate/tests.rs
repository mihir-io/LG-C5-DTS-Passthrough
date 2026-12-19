use super::*;

const STOCK: &str = "2c0f7f07150750570600675400";
const BROAD: &str = "320f7f071507505706003d1ec05f7e07675400";
const BOUNDED: &str = "320f7f071507505706003d04c05f5401675400";
const CORE: &str = "2f0f7f071507505706003d04c0675400";
const OPT: &str = "2c095707150750570701670407";
const OPT_HD: &str = "320957071507505707013d1ec05f7e07670407";
const OPT_CORE: &str = "2f0957071507505707013d04c0670407";

pub(super) fn request(
    p: usize,
    sink: usize,
    stock: &str,
    proposed: &str,
    builtin: bool,
) -> Request {
    let input = |s| {
        edid::hex(&edid::fixture(
            p,
            if p.is_multiple_of(2) { 128 } else { 256 },
            s,
        ))
    };
    let mut menu =
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"});
    menu[format!("inputAudioFormatHDMI{p}")] = json!("bitstream");
    let mut context = Context {
        driver: 7,
        services: 2,
        connection: 90,
        levels: [1; 4],
        model: profile::TRIAL.into(),
        state: json!({"arcActivation":"eARC","audioDeviceType":"arc","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]}),
        info: json!({"arcHDMIPort":sink,"eARC":true,"edidInfo":[{"port":p,"dynamicEdid":true,"SADs":proposed,"SADB":"835f0000"}]}),
        control: json!({"inputPort":p,"inputType":"hdmi","ctrlType":2,"sads":stock,"sadb":"835f0000"}),
        menu,
        core_for: None,
    };
    if builtin {
        context.control =
            json!({"inputPort":p,"inputType":"hdmi","ctrlType":1,"sads":"","sadb":""});
        context.menu["soundOutput"] = json!("external_optical");
    }
    Request {
        profile: Hardware::C5,
        port: p,
        stock: input(stock),
        proposed: input(proposed),
        before: context.clone(),
        after: context,
    }
}
pub(super) fn confirm(c: &mut Context, route: Route) {
    c.core_for = Some(Confirmation {
        route,
        connection: c.connection,
        services: c.services,
    });
}
fn propose(r: &mut Request) -> Value {
    r.after = r.before.clone();
    generate(r).unwrap()
}
fn target(r: &mut Request) -> String {
    propose(r)["edit"]["target"].as_str().unwrap().into()
}

#[test]
fn first_offer_is_bounded_and_stable_on_every_input() {
    for p in 1..=4 {
        for sink in 1..=4 {
            for initial in [STOCK, BROAD, CORE, BOUNDED] {
                let mut r = request(p, sink, STOCK, initial, false);
                if p == sink {
                    assert_eq!(generate(&r), Err("return channel"));
                    continue;
                }
                let out = propose(&mut r);
                assert_eq!(out["edit"]["target"], BOUNDED);
                assert_eq!(
                    out["edit"]["before"] == out["edit"]["after"],
                    initial == BOUNDED
                );
                r.before.state["arcActivation"] = json!("ARC");
                assert_eq!(target(&mut r), STOCK);
                confirm(&mut r.before, Route::Arc);
                assert_eq!(target(&mut r), CORE);
                r.before.connection += 1;
                assert_eq!(target(&mut r), STOCK);
                r.before.state["arcActivation"] = json!("eARC");
                assert_eq!(target(&mut r), BOUNDED);
            }
        }
    }
}

#[test]
fn missing_receiver_table_needs_independent_arc_confirmation() {
    let mut r = request(1, 2, STOCK, BROAD, false);
    r.before.state["advancedEarcCapability"] = Value::Null;
    r.after = r.before.clone();
    assert_eq!(generate(&r), Err("receiver capabilities unavailable"));
    r.before.state["arcActivation"] = json!("ARC");
    assert_eq!(target(&mut r), STOCK);
    confirm(&mut r.before, Route::Arc);
    assert_eq!(target(&mut r), CORE);
}

#[test]
fn builtin_never_inherits_earc_and_confirmation_is_scoped() {
    for (p, sink) in [(1, 2), (2, 4), (3, 1), (4, 3)] {
        for initial in [OPT, OPT_HD, OPT_CORE] {
            let mut r = request(p, sink, OPT, initial, true);
            assert_eq!(target(&mut r), OPT);
            confirm(&mut r.before, Route::Arc);
            assert_eq!(target(&mut r), OPT);
            confirm(&mut r.before, Route::Optical);
            assert_eq!(target(&mut r), OPT_CORE);
            r.before.services += 1;
            assert_eq!(target(&mut r), OPT);
            confirm(&mut r.before, Route::Optical);
            r.before.menu["soundOutputDigital"] = json!("auto");
            assert_eq!(target(&mut r), OPT);
        }
    }
}

#[test]
fn changed_observation_never_returns_a_stale_candidate() {
    for change in 0..9 {
        let mut r = request(4, 2, STOCK, BROAD, false);
        match change {
            0 => r.after.driver = 0,
            1 => r.after.services += 1,
            2 => r.after.connection += 1,
            3 => r.after.levels[3] = 0,
            4 => r.after.menu["soundOutput"] = json!("external_optical"),
            5 => r.after.state["advancedEarcCapability"] = json!([]),
            6 => r.after.control["ctrlType"] = json!(1),
            7 => r.after.info["arcHDMIPort"] = json!(1),
            _ => r.after.model = "TrueHD".into(),
        }
        assert_eq!(generate(&r), Err("connection or settings changed"));
    }
}

#[test]
fn off_or_lost_support_removes_only_owned_descriptors() {
    for change in 0..10 {
        let mut r = request(3, 2, STOCK, BROAD, false);
        match change {
            0 => r.before.driver = 0,
            1 => r.before.model = "TrueHD".into(),
            2 => r.before.levels[1] = 0,
            3 => r.before.state["advancedEarcCapability"] = json!([{"hexSAD":"5f5403"}]),
            4 => r.before.menu["inputAudioFormatHDMI3"] = json!("pcm"),
            5 => r.before.menu["soundOutput"] = json!("tv_speaker"),
            6 => r.before.menu["soundOutput"] = json!("bt_soundbar"),
            7 => r.before.menu["eArcSupport"] = json!("off"),
            8 => r.before.menu["soundOutputDigital"] = json!("auto"),
            _ => r.before.info["eARC"] = json!(false),
        }
        assert_eq!(propose(&mut r)["image"], r.stock);
    }
}

#[test]
fn preserve_native_unknown_or_inconsistent_images() {
    for change in 0..10 {
        let mut r = request(1, 2, STOCK, BROAD, false);
        match change {
            0 => r.profile = Hardware::Unknown,
            1 => r.profile = Hardware::Native,
            2 => r.stock = r.proposed.clone(),
            3 => r.stock = edid::hex(&edid::fixture(1, 128, STOCK)),
            4 => r.before.control["inputPort"] = json!(4),
            5 => r.before.info["edidInfo"][0]["SADB"] = json!("83010000"),
            6 => r.before.info["edidInfo"][0]["SADs"] = json!(STOCK),
            7 => r.before.connection = 0,
            8 => r.before.levels[0] = 0,
            _ => r.proposed = edid::hex(&edid::fixture(1, 256, &BROAD.replace("5f7e07", "5f5403"))),
        }
        r.after = r.before.clone();
        assert!(generate(&r).is_err());
    }
}

#[test]
fn built_in_optical_table_is_never_used_to_generate_earc() {
    let mut r = request(3, 2, OPT, OPT_HD, true);
    r.before.menu["soundOutput"] = json!("external_arc");
    r.after = r.before.clone();
    assert_eq!(generate(&r), Err("unexpected built-in route"));
}

#[test]
fn capacity_of_the_cta_tail_can_lower_the_offer() {
    for (timing, expected) in [(105, CORE), (109, STOCK)] {
        let mut r = request(4, 2, STOCK, STOCK, false);
        let mut data = decode(&r.stock).unwrap();
        let b = &mut data[128..];
        b[2] = timing as u8;
        b[27..timing].copy_from_slice(&[0x41, 1].repeat((timing - 27) / 2));
        b[timing..timing + 18].fill(2);
        b[127] = b[..127].iter().fold(0u8, |s, x| s.wrapping_sub(*x));
        r.stock = edid::hex(&data);
        r.proposed = r.stock.clone();
        let v = propose(&mut r);
        assert_eq!(v["capacity_limited"], true);
        assert_eq!(v["edit"]["target"], expected);
    }
}

#[test]
fn capacity_fallback_does_not_evict_other_codecs() {
    for (initial, expected) in [
        (
            "2f0f7f071507505706004d0200675400",
            "320f7f071507505706004d02003d04c0675400",
        ),
        (
            "320f7f071507505706004d02006754001d0401",
            "320f7f071507505706004d02006754001d0401",
        ),
    ] {
        let mut r = request(1, 2, initial, initial, false);
        let v = propose(&mut r);
        assert_eq!(v["capacity_limited"], true);
        assert_eq!(v["edit"]["target"], expected);
    }
}
