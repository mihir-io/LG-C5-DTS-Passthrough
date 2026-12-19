use super::*;

const STOCK: &str = "2c0f7f07150750570600675400";
const HD: &str = "320f7f071507505706003d1ec05f7e07675400";
const CORE: &str = "2f0f7f071507505706003d04c0675400";

fn edid_for(p: usize, audio: &str) -> String {
    edid::hex(&edid::fixture(
        p,
        if p.is_multiple_of(2) { 128 } else { 256 },
        audio,
    ))
}

fn source(front: usize, sink: usize) -> Capture {
    let mut menu =
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"});
    for p in 1..=4 {
        menu[format!("inputAudioFormatHDMI{p}")] = json!("bitstream");
    }
    Capture {
        front: front.to_string(),
        model: profile::TRIAL.into(),
        driver: 17,
        transport: true,
        levels: [1; 4],
        menu,
        services: 9,
        state: json!({"audioDeviceType":"arc","arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]}),
        info: json!({"arcHDMIPort":sink,"eARC":true}),
        controls: json!({}),
        ports: std::array::from_fn(|i| edid_for(i + 1, HD)),
    }
}

fn inspect(c: Capture) -> Assessment {
    assess(&c.view().unwrap(), true)
}

#[test]
fn every_source_and_return_port_permutation() {
    for sink in 1..=4 {
        for front in 1..=4 {
            let a = inspect(source(front, sink));
            assert_eq!(a.selected, Some(front));
            assert_eq!(a.inputs[sink - 1], Profile::ReturnChannel);
            if front == sink {
                assert_eq!(a.state, State::WaitingForInput);
            } else {
                assert_eq!(a.state, State::TransportPresent);
                assert_eq!(a.inputs[front - 1], Profile::Matches);
            }
        }
    }
}

#[test]
fn independent_receiver_only_accepts_an_offer_with_matching_limits() {
    for (sad, limited) in [("5F5403", "5f5401"), ("5f4401", "5f4401")] {
        let capture = |audio: &str| {
            let mut c = source(4, 1);
            c.state["advancedEarcCapability"] = json!([{"hexSAD":sad},{"hexSAD":"3D04C0"}]);
            c.ports[3] = edid_for(4, audio);
            c
        };
        let view = capture(HD).view().unwrap();
        assert!(view.output.hd && !view.output.receiver.measured_pair);
        assert_eq!(assess(&view, true).state, State::WaitingForProfile);
        let audio = format!("320f7f071507505706003d04c0{limited}675400");
        assert_eq!(inspect(capture(&audio)).state, State::TransportPresent);
        let mut c = capture(&audio);
        c.state["arcActivation"] = json!("ARC");
        assert_eq!(inspect(c).inputs[3], Profile::HdOnCoreRoute);
    }
}

#[test]
fn inactive_profile_waits_then_needs_a_real_driver_readback() {
    let pending = |front| {
        let mut c = source(front, 2);
        c.ports[3] = edid_for(4, STOCK);
        c.info["edidInfo"] = json!([{"port":4,"dynamicEdid":true,"SADs":HD,"SADB":"835f0000"}]);
        c.controls = json!({"data":[{"inputPort":4,"inputType":"hdmi","ctrlType":2,"sads":HD,"sadb":"835f0000"}]});
        c
    };
    let a = inspect(pending(1));
    assert_eq!(a.inputs[3], Profile::AwaitSelection);
    assert_eq!(a.state, State::TransportPresent);
    let a = inspect(pending(4));
    assert_eq!(a.inputs[3], Profile::AwaitLg);
    assert_eq!(a.state, State::WaitingForProfile);
    let mut selected = pending(4);
    selected.ports[3] = edid_for(4, HD);
    assert_eq!(inspect(selected).state, State::TransportPresent);
}

#[test]
fn lost_connection_home_and_late_source_reacquire_without_a_deadline() {
    let mut t = Tracker::default();
    let frame = source(4, 2).view().unwrap();
    assert_eq!(sample(&mut t, 1, &frame)["assessment"]["state"], "settling");
    assert_eq!(
        sample(&mut t, 620001, &frame)["assessment"]["state"],
        "transport_present"
    );
    let mut c = source(4, 2);
    c.levels[3] = 0;
    c.front = "home".into();
    let idle = c.view().unwrap();
    assert!(!t.see(900_000, idle.clone()));
    assert!(t.see(1_600_000, idle.clone()));
    assert_eq!(assess(&idle, true).state, State::WaitingForInput);
    assert_eq!(assess(&idle, true).inputs[3], Profile::Disconnected);
    let later = 3 * 3600 * 1_000_000u64;
    assert!(!t.see(later, frame.clone()));
    assert!(t.see(later + 620_000, frame.clone()));
    // Even a byte-identical snapshot after another unattended gap starts over.
    assert!(!t.see(later * 2, frame.clone()));
    assert!(t.see(later * 2 + 620_000, frame));
}

#[test]
fn route_ceiling_is_enforced_before_settling_even_with_stale_controls() {
    for route in ["ARC", "Optical", "core-only eARC"] {
        let mut c = source(3, 2);
        match route {
            "ARC" => c.state["arcActivation"] = json!("ARC"),
            "Optical" => c.menu["soundOutput"] = json!("external_optical"),
            _ => c.state["advancedEarcCapability"] = json!([{"hexSAD":"3d04c0"}]),
        }
        c.ports[3] = edid_for(4, &HD.replace("5f7e07", "5f5401"));
        let v = c.view().unwrap();
        let a = assess(&v, false);
        assert_eq!((a.limit, a.state), (Limit::Core, State::Settling));
        assert_eq!(a.inputs[0], Profile::HdOnCoreRoute);
        assert_eq!(a.inputs[2], Profile::HdOnCoreRoute);
        assert_eq!(a.inputs[3], Profile::HdOnCoreRoute);
        assert_ne!(assess(&v, true).state, State::TransportPresent);
    }
}

#[test]
fn unconfirmed_sink_stays_unconfirmed_with_a_correct_core_edid() {
    for optical in [true, false] {
        let mut c = source(3, 2);
        c.state["arcActivation"] = json!("ARC");
        c.state["advancedEarcCapability"] = json!([{"hexSAD":"150750"}]);
        c.ports[2] = edid_for(3, CORE);
        if optical {
            c.menu["soundOutput"] = json!("external_optical");
        }
        let a = inspect(c);
        assert_eq!(a.limit, Limit::Core);
        assert_eq!(a.inputs[2], Profile::Matches);
        assert_eq!(a.state, State::UnconfirmedSink);
    }
}

#[test]
fn speaker_pcm_auto_missing_sink_and_absent_driver_never_imply_playback() {
    for (key, value) in [
        ("soundOutput", "tv_speaker"),
        ("soundOutput", "bt_soundbar"),
        ("soundOutputDigital", "auto"),
        ("soundOutputDigital", "pcm"),
        ("eArcSupport", "off"),
    ] {
        let mut c = source(1, 2);
        c.menu[key] = json!(value);
        let a = inspect(c);
        assert_eq!(a.state, State::Suspended);
        assert_eq!(a.inputs[0], Profile::DtsWhileUnavailable);
    }
    let mut c = source(1, 2);
    c.menu["inputAudioFormatHDMI1"] = json!("pcm");
    assert_eq!(inspect(c).state, State::InactiveInput);
    let mut c = source(1, 2);
    c.levels[1] = 0;
    assert_eq!(inspect(c).state, State::Suspended);
    let mut c = source(1, 2);
    c.state["advancedEarcCapability"] = json!([{"hexSAD":"150750"}]);
    assert_eq!(inspect(c).state, State::NoSinkCapability);
    let mut c = source(1, 2);
    c.driver = 0;
    assert_eq!(inspect(c).state, State::DriverAbsent);
    let mut c = source(1, 2);
    c.transport = false;
    assert_eq!(inspect(c).state, State::WaitingForTransport);
    for (model, expected) in [
        ("TrueHD", State::UnexpectedOffer),
        ("other", State::UnknownModel),
    ] {
        let mut c = source(1, 2);
        c.model = model.into();
        assert_eq!(inspect(c).state, expected);
    }
}

#[test]
fn a_stock_profile_alone_does_not_prove_a_clean_shutdown() {
    let mut c = source(1, 2);
    c.ports[0] = edid_for(1, STOCK);
    c.model = "TrueHD".into();
    assert_eq!(inspect(c).state, State::DriverWithStockModel);
}

#[test]
fn model_rollback_can_leave_a_stale_offer_until_lg_regenerates() {
    let mut c = source(4, 2);
    c.driver = 0;
    let mut v = c.view().unwrap();
    assert_eq!(assess(&v, true).state, State::DriverAbsent);
    assert_eq!(assess(&v, false).inputs[3], Profile::DtsWhileUnavailable);
    v.model = "TrueHD".into();
    assert_eq!(assess(&v, true).state, State::UnexpectedOffer);
    let mut c = source(4, 2);
    c.driver = 0;
    c.model = "TrueHD".into();
    c.ports[3] = edid_for(4, STOCK);
    let a = inspect(c);
    assert_eq!(a.state, State::Stock);
    assert_eq!(a.inputs[3], Profile::NoDts);
    // An inactive port can still be stale when the selected socket is clean.
    assert_eq!(a.inputs[0], Profile::DtsWhileUnavailable);
}

#[test]
fn failed_reads_restarts_and_reversed_time_remove_stability() {
    let mut t = Tracker::default();
    let mut at = 0;
    let mut next = |t: &mut Tracker<View>, services: u64, driver: u64| {
        at += 700_000;
        let mut c = source(1, 2);
        c.services = services;
        c.driver = driver;
        step(
            t,
            Record {
                at_us: at,
                sample: Some(c),
            },
        )
        .unwrap()["stable"]
            .as_bool()
            .unwrap()
    };
    assert!(!next(&mut t, 1, 11));
    assert!(next(&mut t, 1, 11));
    assert!(!next(&mut t, 2, 11));
    assert!(next(&mut t, 2, 11));
    assert!(!next(&mut t, 2, 12));
    assert!(next(&mut t, 2, 12));
    assert_eq!(
        step(
            &mut t,
            Record {
                at_us: 0,
                sample: None
            }
        )
        .unwrap()["retry_ms"],
        1000
    );
    assert!(!next(&mut t, 2, 12));
    assert!(next(&mut t, 2, 12));
    let mut same = source(1, 2);
    same.services = 2;
    same.driver = 12;
    assert!(!t.see(1, same.view().unwrap()));
}

#[test]
fn malformed_or_misaddressed_edid_does_not_block_other_inputs() {
    let mut c = source(1, 2);
    c.ports[3] = c.ports[2].clone();
    let a = inspect(c);
    assert_eq!(a.inputs[3], Profile::Unreadable);
    assert_eq!(a.state, State::TransportPresent);
    let mut c = source(4, 2);
    c.ports[3].replace_range(0..2, "01");
    let a = inspect(c);
    assert_eq!(a.inputs[3], Profile::Unreadable);
    assert_eq!(a.state, State::WaitingForProfile);
    let mut c = source(4, 2);
    c.levels[0] = 2;
    assert!(c.view().is_err());
}
