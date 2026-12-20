use super::*;

const FULL: &str = "320f7f071507505706003d1ec05f7e07675400";
const CORE: &str = "2f0f7f071507505706003d04c0675400";
const OPT: &str = "320957071507505707013d1ec05f7e07670407";
const DIRECT: &str = "2c0957071507503d1ec05f7e07";

fn sink_output(route: Route, sink: usize) -> Output {
    let enhanced = route == Route::Earc;
    Output {
        route,
        sink: (route != Route::Optical).then_some(sink),
        receiver: Receiver {
            core_48: enhanced,
            ma_rates: enhanced.then_some(0x54),
            measured_pair: enhanced,
            ..Receiver::default()
        },
        core: route != Route::Suspend,
        hd: enhanced,
        confirmed: enhanced,
    }
}

fn case(
    port: usize,
    sink: usize,
    route: Route,
    data: &[u8],
    mode: &str,
    cache: &str,
    condition: &str,
) -> Result<Option<Action>> {
    let mut links = [1; 4];
    let mut menu = json!({"soundOutputDigital":"passThrough"});
    menu[format!("inputAudioFormatHDMI{port}")] = json!(mode);
    let speaker = if route == Route::Arc { "" } else { "835f0000" };
    let mut ctrl =
        json!({"inputPort":port,"inputType":"hdmi","ctrlType":2,"sads":cache,"sadb":speaker});
    let mut info =
        json!({"edidInfo":[{"port":port,"dynamicEdid":true,"SADs":cache,"SADB":speaker}]});
    if route == Route::Optical {
        ctrl = json!({"inputPort":port,"inputType":"hdmi","ctrlType":1,"sads":"","sadb":""});
    }
    match condition {
        "disconnected" => links[port - 1] = 0,
        "no_sink" => links[sink - 1] = 0,
        "malformed" => ctrl["inputType"] = json!("usb"),
        "ambiguous" => {
            let duplicate = info["edidInfo"][0].clone();
            info["edidInfo"].as_array_mut().unwrap().push(duplicate);
        }
        "speaker" => info["edidInfo"][0]["SADB"] = json!("83000000"),
        _ => (),
    }
    let out = sink_output(route, sink);
    change(
        &Inputs {
            menu: &menu,
            controls: &json!({"data":[ctrl]}),
            info: &info,
            links,
            route: &out,
        },
        port,
        sink,
        data,
        condition != "waiting",
    )
}

#[test]
fn selected_viewer_reverts_after_enable_and_the_cached_offer_can_lag() {
    for port in 1..=4 {
        for sink in 1..=4 {
            for off in [128, 256] {
                let b = edid::fixture(port, off, profile::EARLY);
                let good = edid::fixture(port, off, FULL);
                for cached in [profile::EARLY, FULL] {
                    for stage in ["waiting", "resident"] {
                        let act =
                            case(port, sink, Route::Earc, &b, "bitstream", cached, stage).unwrap();
                        if port == sink {
                            assert!(act.is_none());
                            continue;
                        }
                        let act = act.unwrap();
                        assert_eq!((act.port, act.sink), (port, sink));
                        assert_eq!(act.edit.before, sha(&b));
                        assert_eq!(act.edit.after, sha(&good));
                        assert!(
                            case(port, sink, Route::Earc, &good, "bitstream", cached, stage)
                                .unwrap()
                                .is_none()
                        );
                        let pcm = case(port, sink, Route::Earc, &good, "pcm", cached, stage)
                            .unwrap()
                            .unwrap();
                        assert_eq!(pcm.edit.after, sha(&b));
                    }
                }
            }
        }
    }
}

#[test]
fn direct_arc_and_optical_only_get_core_and_only_with_live_driver() {
    for port in 1..=4 {
        let sink = port % 4 + 1;
        let b = edid::fixture(port, 128, OPT);
        let opt = case(port, sink, Route::Optical, &b, "bitstream", "", "no_sink")
            .unwrap()
            .unwrap();
        assert_eq!(opt.edit.target, "2f0957071507505707013d04c0670407");
        assert!(opt.builtin);
        let arc = edid::fixture(port, 256, DIRECT);
        // A direct ARC offer has no speaker allocation block.
        let mut arc = arc;
        let b = &mut arc[256..];
        b.copy_within(14..127, 10);
        b[123..127].fill(0);
        b[2] -= 4;
        b[127] = b[..127].iter().fold(0u8, |s, v| s.wrapping_sub(*v));
        let c = case(port, sink, Route::Arc, &arc, "bitstream", DIRECT, "")
            .unwrap()
            .unwrap();
        assert_eq!(c.edit.target, "290957071507503d04c0");
        assert!(!c.builtin);
        for route in [Route::Arc, Route::Optical] {
            let out = sink_output(route, sink);
            assert_eq!(desired(&out, "bitstream", false), Some(Offer::Stock));
            assert_eq!(desired(&out, "pcm", true), Some(Offer::Stock));
        }
    }
}

#[test]
fn mismatched_cache_invalid_edid_and_unsupported_modes_are_never_pulsed() {
    let mut b = edid::fixture(3, 256, profile::EARLY);
    for condition in [
        "disconnected",
        "no_sink",
        "malformed",
        "ambiguous",
        "speaker",
    ] {
        assert!(case(
            3,
            2,
            Route::Earc,
            &b,
            "bitstream",
            profile::EARLY,
            condition
        )
        .ok()
        .flatten()
        .is_none());
    }
    assert!(case(3, 2, Route::Earc, &b, "unknown", profile::EARLY, "")
        .unwrap()
        .is_none());
    assert!(
        case(3, 2, Route::Suspend, &b, "bitstream", profile::EARLY, "")
            .unwrap()
            .is_none()
    );
    assert!(case(3, 2, Route::Earc, &b, "bitstream", "foreign", "").is_err());
    assert!(case(1, 2, Route::Earc, &b, "bitstream", profile::EARLY, "").is_err());
    b[309] ^= 1;
    assert!(case(3, 2, Route::Earc, &b, "bitstream", profile::EARLY, "").is_err());
    let b = edid::fixture(3, 256, CORE);
    assert_eq!(
        case(3, 2, Route::Earc, &b, "bitstream", profile::EARLY, "")
            .unwrap()
            .unwrap()
            .edit
            .target,
        FULL
    );
}

#[test]
fn receiver_rates_are_not_promoted_into_a_wider_offer() {
    let mut o = sink_output(Route::Earc, 2);
    o.receiver.measured_pair = false;
    o.receiver.ma_rates = Some(0x44);
    assert_eq!(desired(&o, "bitstream", true), Some(Offer::LimitedHd(0x44)));
    o.hd = false;
    assert_eq!(desired(&o, "bitstream", true), Some(Offer::Core));
    o.core = false;
    assert_eq!(desired(&o, "bitstream", true), Some(Offer::Stock));
}

fn action() -> Action {
    let b = edid::fixture(3, 256, profile::EARLY);
    case(3, 2, Route::Earc, &b, "bitstream", profile::EARLY, "")
        .unwrap()
        .unwrap()
}

#[test]
fn idle_amd_carrier_is_eligible_but_live_bitstreams_and_multichannel_are_deferred() {
    let mut slots = [
        ["HDMI_PORT1", "1", "0", "UNKNOWN", "0", "1"].map(String::from),
        ["HDMI_PORT3", "0", "1", "PCM", "2", "1"].map(String::from),
    ];
    assert!(quiet_pcm("PCM", &slots));
    for encoded in ["DTS", "DTS_HD", "AC3", "TRUEHD", "UNKNOWN"] {
        assert!(!quiet_pcm(encoded, &slots));
    }
    slots[0][3] = "PCM".into();
    slots[0][4] = "2".into();
    assert!(quiet_pcm("PCM", &slots));
    slots[0][4] = "6".into();
    assert!(!quiet_pcm("PCM", &slots));
}

#[test]
fn dropped_reply_failed_readback_and_bounce_do_not_loop() {
    let a = action();
    let mut h = History::default();
    h.observe(0, true, &a.edit.before, true);
    assert!(h.reserve(1, "3", Route::Earc, &a));
    h.observe(200_000, false, "", true);
    h.observe(1_000_000, true, &a.edit.before, true);
    assert_eq!(
        h.observe(5_000_000, true, &a.edit.before, true),
        Some(Event::ProfileUnconfirmed)
    );
    assert!(!h.reserve(90_000_000, "3", Route::Earc, &a));
    h.observe(91_000_000, false, "", true);
    h.observe(95_000_000, false, "", true);
    h.observe(96_000_000, true, &a.edit.before, true);
    assert!(h.reserve(96_000_000, "3", Route::Earc, &a));
}

#[test]
fn verify_exact_image_then_allow_only_one_spontaneous_regression() {
    let a = action();
    let mut h = History::default();
    for at in [1, 10_000_000] {
        assert!(h.reserve(at, "3", Route::Earc, &a));
        assert_eq!(h.observe(at + 20, true, "other", true), None);
        assert_eq!(
            h.observe(at + 100, true, &a.edit.after, true),
            Some(Event::ProfileVerified)
        );
        h.observe(at + 4_000_000, true, &a.edit.after, true);
    }
    assert!(!h.reserve(100_000_000, "3", Route::Earc, &a));
    h.observe(101_000_000, true, &a.edit.before, false);
    assert!(h.reserve(101_000_000, "1", Route::Earc, &a));
    h.observe(102_000_000, true, &a.edit.after, false);
    h.observe(103_000_000, true, &a.edit.before, true);
    assert!(h.reserve(103_000_000, "3", Route::Earc, &a));
    h.observe(104_000_000, true, &a.edit.after, false);
    assert!(!h.reserve(106_000_000, "1", Route::Earc, &a));
}

#[test]
fn low_link_allows_only_explicit_earc_withdrawal_of_known_source_offers() {
    let mut menu = json!({"inputAudioFormatHDMI3":"bitstream"});
    let controls = json!({"data":[{"inputType":"hdmi","ctrlType":2,"inputPort":3,"sads":FULL,"sadb":"835f0000"}]});
    let info = json!({"arcHDMIPort":2,"edidInfo":[{"port":3,"dynamicEdid":true,"SADB":"835f0000","SADs":profile::EARLY}]});
    let stock = edid::fixture(3, 256, profile::EARLY);
    for offer in [Offer::Core, Offer::LimitedHd(0x44), Offer::LimitedHd(0x54)] {
        let live = edid::build(3, &stock, offer).unwrap().1;
        for route in [Route::Earc, Route::Arc, Route::Optical, Route::Suspend] {
            let mut out = sink_output(route, 2);
            for (mode, measured) in [("bitstream", true), ("bitstream", false), ("pcm", true)] {
                out.receiver.measured_pair = measured;
                menu["inputAudioFormatHDMI3"] = json!(mode);
                let inputs = Inputs {
                    menu: &menu,
                    controls: &controls,
                    info: &info,
                    links: [1, 1, 0, 1],
                    route: &out,
                };
                assert!(change(&inputs, 3, 2, &live, true).unwrap().is_none());
                let action = withdraw(&inputs, 3, &live).unwrap();
                if route == Route::Earc && measured && mode == "bitstream" {
                    let a = action.unwrap();
                    assert_eq!(a.edit.after, sha(&stock));
                    assert!(same_source(&a, false, [0, 1]));
                } else {
                    assert!(action.is_none());
                }
            }
        }
    }
}

#[test]
fn restore_core_after_output_change_rejects_the_return_channel() {
    let menu = json!({"inputAudioFormatHDMI3":"bitstream"});
    let controls = json!({"data":[{"inputType":"hdmi","ctrlType":2,"inputPort":3,"sads":CORE,"sadb":"835f0000"}]});
    let mut info = json!({"arcHDMIPort":2,"edidInfo":[{"port":3,"dynamicEdid":true,"SADB":"835f0000","SADs":profile::EARLY}]});
    let live = edid::fixture(3, 256, CORE);
    for sink in [2, 3] {
        info["arcHDMIPort"] = json!(sink);
        let o = sink_output(Route::Earc, sink);
        let inputs = Inputs {
            menu: &menu,
            controls: &controls,
            info: &info,
            links: [1; 4],
            route: &o,
        };
        let a = withdraw(&inputs, 3, &live).unwrap();
        if sink == 3 {
            assert!(a.is_none());
        } else {
            assert_eq!(
                a.unwrap().edit.after,
                sha(&edid::fixture(3, 256, profile::EARLY))
            );
        }
    }
}
