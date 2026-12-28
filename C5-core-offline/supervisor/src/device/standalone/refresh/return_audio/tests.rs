use super::*;

#[test]
fn connected_window_requires_a_fresh_matching_read_after_reconnect() {
    let images = [1, 2, 3, 4].map(|p| format!("digest-{p}"));
    let mut window = Tracker::default();
    for t in [0, 400_000, 800_000] {
        overlap(
            &mut window,
            &Ok(Phase::Connected("same".into())),
            "same",
            || Ok(images.clone()),
            || t,
        );
    }
    assert!(window.see(950_000, images.clone()));
    for i in 0..4 {
        let mut changed = images.clone();
        changed[i].push('x');
        let t = (1 + i as u64) * 1_000_000;
        assert!(!window.see(t, changed));
        assert!(!window.see(t + 100, images.clone()));
        assert!(window.see(t + 700_000, images.clone()));
    }
}

#[test]
fn overlap_discards_untrusted_data_and_falls_back_to_normal_verification() {
    let images = [1, 2, 3, 4].map(|p| format!("digest-{p}"));
    for phase in [
        Ok(Phase::Changed),
        Ok(Phase::Negotiating),
        Ok(Phase::Speaker),
        Ok(Phase::Connected("other".into())),
        Err("missing state"),
        Ok(Phase::Connected("same".into())),
    ] {
        let mut window = Tracker::default();
        assert!(!window.see(1, images.clone()));
        overlap(
            &mut window,
            &phase,
            "same",
            || {
                assert_eq!(phase, Ok(Phase::Connected("same".into())));
                Err("bad checksum")
            },
            || panic!(),
        );
        assert!(!window.see(900_000, images.clone()));
        assert!(window.see(1_600_000, images.clone()));
    }
}

fn inputs() -> (Value, Value, Value) {
    (
        json!({"soundOutput":"external_arc","eArcSupport":"on","soundOutputDigital":"passThrough","inputAudioFormatHDMI2":"bitstream"}),
        json!({"arcActivation":"eARC","audioDeviceType":"arc","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]}),
        json!({"arcHDMIPort":2,"eARC":true}),
    )
}

#[test]
fn hdmi_two_speaker_fallback_is_repaired_once_and_verified() {
    let (mut menu, mut state, mut info) = inputs();
    let sample = |m: &Value, s: &Value, i: &Value, tx| phase(2, m, s, i, &[1; 4], tx);
    let Phase::Connected(id) = sample(&menu, &state, &info, true).unwrap() else {
        panic!()
    };
    let mut r = Recovery::default();
    for (t, device, present) in [
        (230_000, "arc", false),
        (570_000, "none", false),
        (1_230_000, "none", true),
    ] {
        state["arcActivation"] = json!("None");
        state["audioDeviceType"] = json!(device);
        info["eARC"] = json!(present);
        if present {
            menu["soundOutput"] = json!("tv_speaker");
        }
        assert_eq!(
            r.next(t, sample(&menu, &state, &info, false), &id),
            Ok(Step::Wait)
        );
    }
    assert_eq!(
        r.next(1_900_000, sample(&menu, &state, &info, false), &id),
        Ok(Step::Reconnect)
    );
    for t in [2_600_000, 3_400_000] {
        assert_eq!(
            r.next(t, sample(&menu, &state, &info, false), &id),
            Ok(Step::Wait)
        );
    }
    // Even if the sound setting and both Luna replies look good, require
    // an active transmitter, then fresh stable evidence.
    let (menu, mut state, info) = inputs();
    state["advancedEarcCapability"]
        .as_array_mut()
        .unwrap()
        .reverse();
    for (t, tx) in [(4_100_000, false), (4_800_000, false), (5_000_000, true)] {
        assert_eq!(
            r.next(t, sample(&menu, &state, &info, tx), &id),
            Ok(Step::Wait)
        );
    }
    assert_eq!(
        r.next(5_800_000, sample(&menu, &state, &info, true), &id),
        Ok(Step::Verify)
    );
}

#[test]
fn transient_fallback_does_not_write_or_ignore_an_unrelated_output_change() {
    let mut r = Recovery::default();
    let connected = || Ok(Phase::Connected("same".into()));
    assert_eq!(r.next(1, Ok(Phase::Speaker), "same"), Ok(Step::Wait));
    assert_eq!(r.next(500_000, Err("lost sample"), "same"), Ok(Step::Wait));
    assert_eq!(r.next(700_000, Ok(Phase::Speaker), "same"), Ok(Step::Wait));
    assert_eq!(r.next(800_000, connected(), "same"), Ok(Step::Wait));
    assert_eq!(r.next(1_500_000, connected(), "same"), Ok(Step::Verify));
    assert!(!r.requested);
    assert_eq!(r.next(2_500_000, connected(), "other"), Err(PENDING));
    let (mut m, s, mut i) = inputs();
    for change in ["external_optical", "bluetooth", "unknown"] {
        m["soundOutput"] = json!(change);
        let observation = phase(2, &m, &s, &i, &[1; 4], false);
        assert_eq!(r.next(3_000_000, observation, "same"), Err(PENDING));
    }
    m["soundOutput"] = json!("tv_speaker");
    let s = json!({"audioDeviceType":"none","arcActivation":"None"});
    assert_eq!(
        phase(2, &m, &s, &i, &[1, 0, 1, 0], false),
        Ok(Phase::Negotiating)
    );
    i["arcHDMIPort"] = json!(3);
    assert_eq!(phase(2, &m, &s, &i, &[1; 4], false), Ok(Phase::Changed));
}

#[test]
fn invalid_pending_record_cannot_select_a_port_or_supply_settings() {
    let g = Goal {
        port: 2,
        before: sha(b"before"),
        after: sha(b"after"),
        receiver: sha(b"sads"),
    };
    let bytes = serde_json::to_vec(&g).unwrap();
    assert!(bytes.len() < 512);
    assert_eq!(Goal::parse(&bytes).unwrap(), g);
    for (k, v) in [
        ("port", json!(0)),
        ("port", json!(5)),
        ("after", json!(g.before)),
        ("receiver", json!("bad")),
        ("settings", json!({})),
    ] {
        let mut data = serde_json::to_value(&g).unwrap();
        data[k] = v;
        assert!(Goal::parse(&serde_json::to_vec(&data).unwrap()).is_err());
    }
}
