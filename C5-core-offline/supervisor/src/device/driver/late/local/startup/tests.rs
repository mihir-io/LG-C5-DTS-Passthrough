use super::*;

#[test]
fn active_release_accepts_final_telemetry_and_requires_exact_restoration() {
    let ok = "DTS gate restored result=0 words now original";
    let last = "hd status codec=7 output-type=3 matched=1";
    let done = "unloaded";
    assert!(restored(&[ok, done], "original").is_ok());
    assert!(restored(&[last, ok, "hd name codec=7 entries=6", done], "original").is_ok());
    for rows in [
        vec![last, done],
        vec![done, ok],
        vec![ok, ok, done],
        vec![ok, done, last],
        vec!["DTS gate restored result=-1 words now original", ok, done],
        vec!["DTS gate restored result=0 words now different", done],
        vec!["another owner", ok, done],
    ] {
        assert!(restored(&rows, "original").is_err());
    }
}

#[test]
fn manual_release_skips_playback_even_for_the_retained_ac3_graph() {
    // Graylog 2026-12-28, after AC-3 stopped and then the carrier changed
    // to PCM. The HDMI viewer retained the same stopped six-channel slot.
    let (mut f, _) = one_closed();
    f.decoders[1] = ["HDMI_PORT1", "0", "1", "UNKNOWN", "6", "1"].map(str::to_owned);
    f.arc_fields = json!({"Underflow":"392"});
    f.hdmi = ["1", "1", "AC3", "48000", "5184", "468750"].map(str::to_owned);
    for codec in ["AC3", "PCM"] {
        f.hdmi[2] = codec.into();
        assert!(drained_slot(&f, "manager", true, 37).is_none());
        assert!(retained_encoded_port(&f, "manager", true, 37).is_none());
        assert!(parked_pcm_port(&f, "manager", true, 37).is_none());
        let mut removed = 0;
        retire(
            ReleaseMode::Manual,
            || panic!("manual removal queried playback"),
            || Ok(()),
            || {
                removed += 1;
                Ok(())
            },
        )
        .unwrap();
        assert_eq!(removed, 1);
    }
}

#[test]
fn manual_release_interrupts_playback_but_never_forces_kernel_removal() {
    let busy = || Err("active decoder");
    let release = |mode| retire(mode, busy, || Ok(()), || Ok(()));
    assert_eq!(release(ReleaseMode::Manual), Ok(()));
    assert_eq!(release(ReleaseMode::Guarded), Err("active decoder"));
    for mode in [ReleaseMode::Manual, ReleaseMode::Guarded] {
        for reason in [
            "driver replaced",
            "driver changing",
            "DSP reset",
            "driver busy",
            "power transition",
        ] {
            assert_eq!(
                retire(
                    mode,
                    || Ok(()),
                    || Err(reason),
                    || panic!("unauthorized removal")
                ),
                Err(reason)
            );
        }
        let mut attempts = 0;
        assert_eq!(
            retire(
                mode,
                || Ok(()),
                || Ok(()),
                || {
                    attempts += 1;
                    Err("kernel busy")
                }
            ),
            Err("kernel busy")
        );
        assert_eq!(attempts, 1);
    }
}

#[test]
fn driver_audit_accepts_busy_or_empty_slots_without_authorizing_replay() {
    let rows = [
        "decoded LG layout; valid",
        "hdmi set_output=present",
        "hdmi break walk complete ok",
        "hdmi adec table=checked stride=96 codec=+20 open=+8 started=+10",
        "hdmi cb_output_status=ok shape=1 x bound=4 hd-supported=1",
        "hdmi cb name-load=ok entries=6",
        "hdmi adec0 codec@a=0 open@b=0 started@c=0",
        "hdmi adec1 codec@d=1 open@e=1 started@f=1",
        "clock3 ready=1 enabled=1 arc-callback=1 result=0 rate=48000 channels=2",
        "output3 type=3 codec=0 channels=0 rate=48000 on=1 edge=0 source=a",
        "hdmi gate stock(returns 0) test words=original",
        "audit complete; unloading",
    ];
    let check = |slot: &str, edge: &str| {
        let mut events: Vec<_> = rows.iter().map(|r| format!("earc_route: {r}")).collect();
        events[7] = format!("earc_route: hdmi adec1 codec@d={slot}");
        events[9] = events[9].replace("edge=0", edge);
        resident_audit(&events)
    };
    for codec in [0, 1, 7, 48, 51, 85] {
        assert_eq!(
            check(&format!("{codec} open@e=1 started@f=1"), "edge=1"),
            Ok("original".into())
        );
    }
    assert!(check("0 open@e=1 started@f=1", "edge=0").is_ok());
    assert!(check("0 open@e=0 started@f=0", "edge=0").is_ok());
    assert!(check("0 open@e=0 started@f=1", "edge=1").is_err());
    assert!(check("0 open@e=1 started@f=1", "edge=-1").is_err());
    assert!(check("1 open@e=1 started@f=2", "edge=0").is_err());
}

#[test]
fn manager_can_inspect_silent_graph_but_release_requires_owner() {
    assert_eq!(quiet_port("manager", true, 37), Ok((1, false)));
    assert!(quiet_port("manager", true, 0).is_err());
    for owner in [0, 37] {
        assert_eq!(quiet_port("manager", false, owner), Ok((1, false)));
        for release in [true, false] {
            for name in ["", "transition", "other", "manager2", "0", "5"] {
                assert!(quiet_port(name, release, owner).is_err());
            }
            assert_eq!(quiet_port("home", release, owner), Ok((1, false)));
            for i in 1..=4 {
                assert_eq!(quiet_port(&i.to_string(), release, owner), Ok((i, true)));
            }
        }
    }
}
#[test]
fn stale_clock_release_requires_a_complete_stopped_graph() {
    let mut frame = Frame {
        begin: 0,
        end: 0,
        owner: 37,
        hdmi: ["1", "1", "PCM", "192000", "20736", "468750"].map(str::to_owned),
        decoders: vec![
            ["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"].map(str::to_owned),
            ["HDMI_PORT1", "0", "1", "UNKNOWN", "2", "1"].map(str::to_owned),
        ],
        outputs: (
            0,
            ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(str::to_owned),
            ["1", "1", "0", "PCM", "1", "0"].map(str::to_owned),
            ["On", "1", "0"].map(str::to_owned),
        ),
        arc_on: "0".into(),
        arc_fields: json!({"Underflow":"4"}),
        optic_fields: json!({}),
        edid: STOCK3.into(),
        input1: STOCK1.into(),
    };
    let bound = |f: &Frame| {
        retained_encoded_port(f, "manager", true, 37)
            .or_else(|| drained_slot(f, "manager", true, 37).map(|(_, port)| port))
    };
    for n in 1..=4 {
        frame.decoders[1][0] = format!("HDMI_PORT{}", driver_index(n).unwrap());
        assert_eq!(bound(&frame), Some(n));
        frame.decoders.swap(0, 1);
        assert_eq!(bound(&frame), Some(n));
        frame.decoders.swap(0, 1);
    }
    for k in ["DTS", "AC3", "TRUEHD", "NO_AUDIO"] {
        let mut f = frame.clone();
        f.hdmi[2] = k.into();
        assert_eq!(bound(&f), None);
    }
    for (front, release, id) in [
        ("manager", false, 37),
        ("manager", true, 0),
        ("manager", true, 3),
        ("home", true, 37),
        ("1", true, 37),
    ] {
        assert!(retained_encoded_port(&frame, front, release, id).is_none());
        assert!(drained_slot(&frame, front, release, id).is_none());
    }
    for (slot, k, v) in [
        (1, 1, "1"),
        (1, 2, "0"),
        (1, 3, "DTS"),
        (1, 0, "APP"),
        (0, 1, "1"),
        (0, 5, "1"),
    ] {
        let mut f = frame.clone();
        f.decoders[slot][k] = v.into();
        assert!(bound(&f).is_none());
    }
    for (idx, v) in [(3, "Pass-Through"), (4, "0"), (5, "2")] {
        let mut f = frame.clone();
        f.outputs.2[idx] = v.into();
        assert!(bound(&f).is_none());
    }
    frame.hdmi[3] = "48000".into();
    assert_eq!(bound(&frame), Some(4));
    frame.hdmi[2] = "DTS_HD".into();
    assert_eq!(bound(&frame), None);
    for (label, rate) in [("DTS_HD", "192000"), ("DTS", "48000")] {
        frame.hdmi[2] = label.into();
        frame.hdmi[3] = rate.into();
        assert_eq!(bound(&frame), Some(4));
        assert!(retained_encoded_port(&frame, "manager", false, 37).is_none());
        assert!(retained_encoded_port(&frame, "4", true, 37).is_none());
        let mut active = frame.clone();
        active.decoders[1][1] = "1".into();
        assert_eq!(bound(&active), None);
        let mut encoded = frame.clone();
        encoded.outputs.2[3] = "Pass-Through".into();
        assert_eq!(bound(&encoded), None);
    }
    frame.outputs.1[2] = "1".into();
    assert_eq!(bound(&frame), None);
}
#[test]
fn retained_dts_needs_advancing_video_and_stationary_audio_on_the_same_link() {
    let a = Link {
        audio: 47_654,
        video: 866_432,
        generation: [29, 77, 0, 149],
    };
    let b = Link {
        video: a.video + 14,
        ..a
    };
    let at = 95_000;
    assert_eq!(idle_events(a, b, at), Some((a.audio, a.generation)));
    for other in [
        a,
        Link {
            audio: b.audio + 1,
            ..b
        },
        Link { audio: 0, ..b },
        Link { video: 0, ..b },
        Link {
            video: a.video + 120,
            ..b
        },
        Link {
            generation: [29, 78, 0, 149],
            ..b
        },
    ] {
        assert!(idle_events(a, other, at).is_none());
    }
    assert!(idle_events(a, b, 501_000).is_none());
    assert!(idle_events(a, b, 5_000).is_none());
    assert!(idle_events(Link { audio: 0, ..a }, Link { audio: 0, ..b }, at).is_none());
    let c = Link {
        audio: b.audio + 1,
        ..b
    };
    assert_ne!(
        idle_events(a, b, at),
        idle_events(
            c,
            Link {
                video: c.video + 14,
                ..c
            },
            at
        )
    );
}
fn parked_manager_frame() -> Frame {
    Frame {
        begin: 12,
        end: 15,
        owner: 37,
        hdmi: ["1", "1", "PCM", "48000", "5824", "562500"].map(str::to_owned),
        decoders: vec![
            ["HDMI_PORT3", "0", "1", "PCM", "2", "1"].map(str::to_owned),
            ["HDMI_PORT1", "0", "1", "UNKNOWN", "0", "1"].map(str::to_owned),
        ],
        outputs: (
            14,
            ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(str::to_owned),
            ["1", "1", "0", "Pass-Through", "1", "2"].map(str::to_owned),
            ["On", "1", "2"].map(str::to_owned),
        ),
        arc_on: "0".into(),
        arc_fields: json!({"Underflow":"94495"}),
        optic_fields: json!({"underflow":"0"}),
        edid: STOCK1.into(),
        input1: STOCK1.into(),
    }
}

#[test]
fn stopped_pcm_requires_distinct_bound_muted_slots_for_two_open_decoders() {
    let frame = parked_manager_frame();
    let port = |f: &Frame| parked_pcm_port(f, "manager", true, 37);
    assert!(idle_state(&frame, 1).is_none());
    assert!(retained_encoded_port(&frame, "manager", true, 37).is_none());
    for source in 1..=4 {
        for other in 1..=4 {
            let mut f = frame.clone();
            f.decoders[0][0] = format!("HDMI_PORT{}", 4 - source);
            f.decoders[1][0] = format!("HDMI_PORT{}", 4 - other);
            for _ in 0..2 {
                assert_eq!(port(&f), (source != other).then_some(source));
                f.decoders.swap(0, 1);
            }
        }
    }
    for (front, release, id) in [
        ("home", true, 37),
        ("1", true, 37),
        ("manager", false, 37),
        ("manager", true, 0),
        ("manager", true, 38),
    ] {
        assert!(parked_pcm_port(&frame, front, release, id).is_none());
    }
    for slot in 0..2 {
        for (index, value) in [
            (0, "APP"),
            (1, "1"),
            (2, "0"),
            (3, "DTS"),
            (4, "6"),
            (5, "0"),
        ] {
            let mut f = frame.clone();
            f.decoders[slot][index] = value.into();
            assert!(port(&f).is_none());
        }
    }
    for (index, value) in [
        (0, "0"),
        (1, "0"),
        (2, "DTS_HD"),
        (2, "DTS"),
        (2, "TRUEHD"),
        (3, "192000"),
        (4, "0"),
        (5, "0"),
    ] {
        let mut f = frame.clone();
        f.hdmi[index] = value.into();
        assert!(port(&f).is_none());
    }
    for (index, value) in [(1, "0"), (3, "DTS"), (4, "7"), (5, "6")] {
        let mut f = frame.clone();
        f.outputs.2[index] = value.into();
        assert!(port(&f).is_none());
    }
    let mut f = frame.clone();
    f.outputs.1[0] = "1".into();
    assert!(port(&f).is_none());
    f = frame;
    f.outputs.3[0] = "Off".into();
    assert!(port(&f).is_none());
}

#[test]
fn only_empty_pcm_fifo_progresses_during_a_stable_release() {
    let a = Link {
        audio: 50,
        video: 60,
        generation: [1, 2, 3, 4],
    };
    let b = Link {
        audio: 56,
        video: 66,
        ..a
    };
    let mut frame = parked_manager_frame();
    let old = (
        parked_sample(frame.clone(), a).unwrap(),
        crate::Stats::new(),
    );
    frame.arc_fields["Underflow"] = json!("94795");
    frame.outputs.0 += 17;
    let next = (
        parked_sample(frame.clone(), b).unwrap(),
        crate::Stats::new(),
    );
    assert!(continuous(Some(&old), Some(&next)));
    assert!(!continuous(Some(&next), Some(&old)));
    assert!(!continuous(Some(&old), None));
    for link in [
        a,
        Link {
            generation: [9; 4],
            ..b
        },
        Link { audio: 0, ..b },
        Link { video: 1, ..b },
    ] {
        assert!(!old
            .0
            .continues(&parked_sample(frame.clone(), link).unwrap()));
    }
    let mut changed = next.clone();
    changed.1.insert("calls_seen".into(), 1);
    assert!(!continuous(Some(&old), Some(&changed)));
    for underflow in ["94495", "0"] {
        let mut f = frame.clone();
        f.arc_fields["Underflow"] = json!(underflow);
        assert!(!old.0.continues(&parked_sample(f, b).unwrap()));
    }
    frame.optic_fields["underflow"] = json!("1");
    assert!(!old.0.continues(&parked_sample(frame, b).unwrap()));
    let mut ordinary = old.0;
    ordinary.feed = None;
    let mut changed = ordinary.clone();
    changed.underflow += 1;
    assert!(!ordinary.continues(&changed));
}

fn drained_fixture() -> (Frame, [String; 2]) {
    let mut f = parked_manager_frame();
    f.decoders[0][3] = "UNKNOWN".into();
    f.hdmi = ["1", "1", "EAC3", "768000", "23296", "140625"].map(str::to_owned);
    f.outputs.2 = ["1", "1", "0", "PCM", "1", "0"].map(str::to_owned);
    f.outputs.3 = ["On", "1", "0"].map(str::to_owned);
    f.arc_fields = json!({"Underflow":"108204"});
    let rows = std::array::from_fn(|i| {
        format!("Connect={}\nStart=0\nMute=1\nCurCodec=UNKNOWN\nSrcChannel={}\nOpen=1\nSrcCodec=UNKNOWN\nSrcBitrate=0\nSrcSamplingRate=0\nOutputCodec=PCM\nOutputChannel={}\nUserCodec={}\n",
        f.decoders[i][0],f.decoders[i][4],f.decoders[i][4],if i==0 {"EAC3"} else {"UNKNOWN"})
    });
    (f, rows)
}

#[test]
fn manager_retires_the_observed_alternating_earc_graph_only_when_drained() {
    let (mut f, mut rows) = drained_fixture();
    for slot in [0, 1] {
        assert_eq!(drained_slot(&f, "manager", true, 37), Some((slot, 1)));
        let proof = |frame| drained_frame(frame, slot, [&rows[0], &rows[1]]).unwrap();
        let first = proof(f.clone());
        let mut gap = f.clone();
        gap.hdmi[1] = "0".into();
        gap.hdmi[2] = "NO_AUDIO".into();
        assert_eq!(proof(gap), first);
        for (index, value) in [(3, "192000"), (4, "6144"), (5, "280000")] {
            let mut changed = f.clone();
            changed.hdmi[index] = value.into();
            assert_ne!(proof(changed), first);
        }
        rows.swap(0, 1);
        f.decoders.swap(0, 1);
    }
    for (front, release, id) in [
        ("manager", false, 37),
        ("manager", true, 0),
        ("1", true, 37),
        ("home", true, 37),
        ("manager", true, 9),
    ] {
        assert!(drained_slot(&f, front, release, id).is_none());
    }
    for i in 0..2 {
        for (key, value) in [
            ("SrcBitrate", "1"),
            ("SrcSamplingRate", "48000"),
            ("SrcCodec", "DTS"),
            ("Start", "1"),
            ("Mute", "0"),
            ("OutputCodec", "DTS"),
            ("OutputChannel", "8"),
            ("Open", "0"),
            ("UserCodec", "DTS"),
        ] {
            let mut r = rows.clone();
            r[i] = r[i]
                .lines()
                .map(|line| {
                    if line.starts_with(&format!("{key}=")) {
                        format!("{key}={value}")
                    } else {
                        line.to_owned()
                    }
                })
                .collect::<Vec<_>>()
                .join("\n");
            assert!(drained_frame(f.clone(), 0, [&r[0], &r[1]]).is_err());
        }
        for (k, v) in [(1, "1"), (2, "0"), (3, "EAC3"), (5, "0")] {
            let mut g = f.clone();
            g.decoders[i][k] = v.into();
            assert!(drained_slot(&g, "manager", true, 37).is_none());
        }
    }
    for (k, v) in [(3, "Pass-Through"), (4, "5"), (5, "2")] {
        let mut g = f.clone();
        g.outputs.2[k] = v.into();
        assert!(drained_slot(&g, "manager", true, 37).is_none());
    }
}

#[test]
fn drained_release_restarts_on_boundary_activity() {
    let (f, rows) = drained_fixture();
    let a = Link {
        audio: 145547,
        video: 145551,
        generation: [473, 157, 0, 165],
    };
    let b = Link {
        audio: 145574,
        video: 145578,
        ..a
    };
    let mut sample = parked_sample(f.clone(), a).unwrap();
    sample.stopped = Some(Box::new(drained_frame(f, 0, [&rows[0], &rows[1]]).unwrap()));
    sample.feed = Some(Feed::Drained(a));
    let mut next = sample.clone();
    next.feed = Some(Feed::Drained(b));
    assert!(sample.continues(&next));
    next.underflow += 1;
    assert!(!sample.continues(&next));
    next.underflow -= 1;
    next.feed = Some(Feed::Drained(Link {
        generation: [9; 4],
        ..b
    }));
    assert!(!sample.continues(&next));
    next.feed = Some(Feed::Parked(b));
    assert!(!sample.continues(&next));
}

#[test]
fn manager_retained_pcm_needs_a_live_video_link_and_no_new_audio_infoframes() {
    let (mut f, mut rows) = drained_fixture();
    f.hdmi = ["1", "1", "PCM", "192000", "20736", "468750"].map(str::to_owned);
    rows[0] = rows[0].replace("UserCodec=EAC3", "UserCodec=PCM");
    assert_eq!(drained_slot(&f, "manager", true, 37), Some((0, 1)));
    let a = Link {
        audio: 16398,
        video: 135769,
        generation: [6, 27, 0, 46],
    };
    let b = Link { video: 135834, ..a };
    let (first, last) = drained_transport(&f.hdmi, a, b, 450_000).unwrap();
    let mut sample = parked_sample(f.clone(), a).unwrap();
    sample.stopped = Some(Box::new(
        drained_frame(f.clone(), 0, [&rows[0], &rows[1]]).unwrap(),
    ));
    sample.feed = Some(first);
    let mut next = sample.clone();
    next.feed = Some(last);
    assert!(sample.continues(&next));
    next.underflow += 1;
    assert!(!sample.continues(&next));
    next.underflow -= 1;
    for changed in [
        a,
        Link { audio: 16400, ..b },
        Link {
            generation: [7, 27, 0, 46],
            ..b
        },
    ] {
        next.feed = Some(Feed::DrainedIdle(changed));
        assert!(!sample.continues(&next));
    }
    let live = Link {
        audio: a.audio + 65,
        ..b
    };
    next.feed = Some(drained_transport(&f.hdmi, a, live, 450_000).unwrap().1);
    assert!(!sample.continues(&next));
    for changed in [
        a,
        Link { audio: 0, ..b },
        Link {
            generation: [7, 27, 0, 46],
            ..b
        },
    ] {
        assert!(drained_transport(&f.hdmi, a, changed, 450_000).is_err());
    }
    for (idx, value) in [(2, "DTS_HD"), (1, "0"), (3, "768000")] {
        let mut hdmi = f.hdmi.clone();
        hdmi[idx] = value.into();
        assert!(drained_transport(&hdmi, a, b, 450_000).is_err());
    }
}

#[test]
fn drained_stereo_after_input_change_requires_one_unique_parked_pcm_decoder() {
    let (mut f, mut rows) = drained_fixture();
    f.hdmi = parked_manager_frame().hdmi;
    f.decoders[0][3] = "PCM".into();
    f.decoders[1][4] = "2".into();
    rows[0] = rows[0]
        .replace("UserCodec=EAC3", "UserCodec=PCM")
        .replace("CurCodec=UNKNOWN", "CurCodec=PCM")
        .replace("SrcCodec=UNKNOWN", "SrcCodec=PCM")
        .replace("SrcSamplingRate=0", "SrcSamplingRate=48000");
    rows[1] = rows[1]
        .replace("Channel=0", "Channel=2")
        .replace("UserCodec=UNKNOWN", "UserCodec=PCM");
    let slot = |f: &Frame| drained_slot(f, "manager", true, 37);
    for i in [0, 1] {
        assert_eq!(slot(&f), Some((i, 1)));
        assert!(drained_frame(f.clone(), i, [&rows[0], &rows[1]]).is_ok());
        for j in [i, 1 - i] {
            for (key, value) in [
                ("Start", "1"),
                ("Mute", "0"),
                ("SrcBitrate", "1"),
                ("SrcCodec", "DTS"),
                ("OutputChannel", "6"),
                ("SrcSamplingRate", "96000"),
                ("UserCodec", "EAC3"),
            ] {
                let mut r = rows.clone();
                r[j] = r[j]
                    .lines()
                    .map(|l| {
                        if l.starts_with(&format!("{key}=")) {
                            format!("{key}={value}")
                        } else {
                            l.to_owned()
                        }
                    })
                    .collect::<Vec<_>>()
                    .join("\n");
                assert!(drained_frame(f.clone(), i, [&r[0], &r[1]]).is_err());
            }
            for (k, v) in [(1, "1"), (2, "0"), (3, "DTS_HD"), (4, "6"), (5, "0")] {
                let mut g = f.clone();
                g.decoders[j][k] = v.into();
                assert!(slot(&g).is_none());
            }
        }
        // A different input rate selects the stopped non-PCM slot.
        // A changed label alone cannot disambiguate equal clocks.
        for (index, value) in [(3, "0"), (2, "DTS"), (1, "0")] {
            let mut g = f.clone();
            g.hdmi[index] = value.into();
            assert!(slot(&g).is_none());
        }
        for codec in ["PCM", "UNKNOWN"] {
            let mut g = f.clone();
            g.decoders[0][3] = codec.into();
            g.decoders[1][3] = codec.into();
            assert!(slot(&g).is_none());
        }
        f.decoders.swap(0, 1);
        rows.swap(0, 1);
    }
    for source in 1..=4 {
        for previous in 1..=4 {
            f.decoders[0][0] = format!("HDMI_PORT{}", 4 - source);
            f.decoders[1][0] = format!("HDMI_PORT{}", 4 - previous);
            assert_eq!(slot(&f), (source != previous).then_some((0, source)));
        }
    }
}

#[test]
fn manager_stale_hd_clock_does_not_select_the_prior_pcm_input() {
    let (mut f, mut rows) = drained_fixture();
    f.hdmi = ["1", "1", "PCM", "192000", "20736", "468751"].map(str::to_owned);
    f.decoders[0][4] = "0".into();
    rows[0] = rows[0]
        .replace("Channel=2", "Channel=0")
        .replace("UserCodec=EAC3", "UserCodec=PCM");
    f.decoders[1][3] = "PCM".into();
    f.decoders[1][4] = "2".into();
    rows[1] = rows[1]
        .replace("Channel=0", "Channel=2")
        .replace("UserCodec=UNKNOWN", "UserCodec=PCM")
        .replace("CurCodec=UNKNOWN", "CurCodec=PCM")
        .replace("SrcCodec=UNKNOWN", "SrcCodec=PCM")
        .replace("SrcSamplingRate=0", "SrcSamplingRate=48000");
    let slot = |f: &Frame| drained_slot(f, "manager", true, 37);
    for i in [0, 1] {
        assert_eq!(slot(&f), Some((i, 1)));
        assert!(drained_frame(f.clone(), i, [&rows[0], &rows[1]]).is_ok());
        for (from, to) in [
            ("SrcSamplingRate=48000", "SrcSamplingRate=192000"),
            ("SrcCodec=PCM", "SrcCodec=DTS"),
            ("UserCodec=PCM", "UserCodec=EAC3"),
            ("SrcBitrate=0", "SrcBitrate=1000"),
        ] {
            let mut r = rows.clone();
            r[1 - i] = r[1 - i].replace(from, to);
            assert!(drained_frame(f.clone(), i, [&r[0], &r[1]]).is_err());
        }
        for j in [i, 1 - i] {
            for (k, v) in [(1, "1"), (2, "0"), (3, "DTS"), (4, "6"), (5, "0")] {
                let mut g = f.clone();
                g.decoders[j][k] = v.into();
                assert!(slot(&g).is_none());
            }
        }
        let mut g = f.clone();
        g.decoders[1 - i][0] = g.decoders[i][0].clone();
        assert!(slot(&g).is_none());
        g = f.clone();
        g.decoders[i][4] = "2".into();
        assert_eq!(slot(&g), Some((i, 1)));
        g.decoders[i][3] = "PCM".into();
        assert!(slot(&g).is_none());
        f.decoders.swap(0, 1);
        rows.swap(0, 1);
    }
}

// The TV reports the incoming carrier separately from the decoder graph.
// A completely closed second slot must not make a stopped PCM graph
// ineligible for retirement. It must not authorize startup, either.
pub(super) fn one_closed() -> (Frame, [String; 2]) {
    let (mut f, mut rows) = drained_fixture();
    f.hdmi = ["1", "1", "PCM", "768000", "23296", "140625"].map(str::to_owned);
    f.arc_fields = json!({"Underflow":"34366"});
    rows[0] = rows[0].replace("UserCodec=EAC3", "UserCodec=PCM");
    f.decoders[1] = CLOSED_SLOT.map(str::to_owned);
    rows[1] = rows[1]
        .replace("Open=1", "Open=0")
        .replace("Mute=1", "Mute=0")
        .replace("Connect=HDMI_PORT1", "Connect=UNKNOWN");
    f.decoders.swap(0, 1);
    rows.swap(0, 1);
    (f, rows)
}

#[test]
fn release_does_not_treat_carrier_rate_as_current_decoder_rate() {
    let (mut f, mut rows) = one_closed();
    let a = Link {
        audio: 236040,
        video: 236040,
        generation: [205, 109, 0, 97],
    };
    let b = Link {
        audio: 236055,
        video: 236055,
        ..a
    };
    let select = |f: &Frame| drained_slot(f, "manager", true, 37);
    assert!(idle_state(&f, 1).is_none());
    assert!(drained_transport(&f.hdmi, a, b, 250000).is_ok());
    for port in 1..=4 {
        let name = format!("HDMI_PORT{}", 4 - port);
        rows[1] = rows[1].replace(
            &format!("Connect={}", f.decoders[1][0]),
            &format!("Connect={name}"),
        );
        f.decoders[1][0] = name;
        for hz in ["768000", "192000", "96000", "48000", "44100", "32000"] {
            f.hdmi[3] = hz.into();
            for slot in [1, 0] {
                assert_eq!(select(&f), Some((slot, port)));
                let frame = drained_frame(f.clone(), slot, [&rows[0], &rows[1]]).unwrap();
                assert!(drained_slot(&f, "manager", false, 37).is_none());
                assert!(drained_slot(&f, "home", true, 37).is_none());
                assert!(drained_slot(&f, "manager", true, 56).is_none());
                for i in 0..2 {
                    let mut g = f.clone();
                    g.decoders[i][1] = "1".into();
                    assert!(select(&g).is_none());
                    for (before, after) in [
                        ("Start=0", "Start=1"),
                        ("SrcBitrate=0", "SrcBitrate=1"),
                        ("SrcCodec=UNKNOWN", "SrcCodec=DTS_HD"),
                        ("SrcSamplingRate=0", "SrcSamplingRate=48000"),
                        ("OutputCodec=PCM", "OutputCodec=DTS"),
                    ] {
                        let mut bad = rows.clone();
                        bad[i] = bad[i].replace(before, after);
                        assert!(drained_frame(f.clone(), slot, [&bad[0], &bad[1]]).is_err());
                    }
                }
                let mut g = f.clone();
                g.decoders[slot][2] = "0".into();
                assert!(select(&g).is_none());
                let mut changed = f.clone();
                changed.hdmi[3] = "88199".into();
                assert_ne!(
                    frame,
                    drained_frame(changed, slot, [&rows[0], &rows[1]]).unwrap()
                );
                f.decoders.swap(0, 1);
                rows.swap(0, 1);
            }
        }
    }
    for (i, v) in [
        (0, "0"),
        (1, "0"),
        (2, "DTS_HD"),
        (2, "UNKNOWN"),
        (3, "0"),
        (3, "bad"),
        (4, "0"),
        (5, "0"),
    ] {
        let mut g = f.clone();
        g.hdmi[i] = v.into();
        assert!(select(&g).is_none());
    }
}

#[test]
fn disconnected_requires_both_closed_and_empty_unmodified_outputs() {
    let (mut f, rows) = one_closed();
    f.decoders[1] = f.decoders[0].clone();
    f.hdmi = ["0", "0", "UNKNOWN", "0", "0", "0"].map(str::to_owned);
    let closed = |f: &Frame| disconnected(f, "manager", true, 37);
    assert!(closed(&f));
    assert_eq!(
        checked_requests(&f, [&rows[0], &rows[0]]).unwrap(),
        ["UNKNOWN", "UNKNOWN"]
    );
    assert!(checked_requests(&f, [&rows[0], &rows[1]]).is_err());
    assert!(!disconnected(&f, "manager", false, 37));
    assert!(!disconnected(&f, "home", true, 37));
    assert!(!disconnected(&f, "manager", true, 77));
    for i in 0..6 {
        let mut g = f.clone();
        g.hdmi[i] = "1".into();
        assert!(!closed(&g));
        for j in 0..2 {
            let mut g = f.clone();
            g.decoders[j][i] = "1".into();
            assert!(!closed(&g));
        }
    }
    for output in [1, 2, 3, 4] {
        let mut g = f.clone();
        match output {
            1 => g.outputs.1[2] = "1".into(),
            2 => g.outputs.2[5] = "2".into(),
            3 => g.outputs.3[2] = "2".into(),
            _ => g.outputs.2[3] = "Pass-Through".into(),
        }
        assert!(!closed(&g));
    }
}

#[test]
fn parked_stereo_with_closed_peer_requires_stopped_pcm_and_consistent_reports() {
    let (mut f, mut rows) = one_closed();
    let pcm = parked_manager_frame();
    f.outputs = pcm.outputs;
    f.hdmi = pcm.hdmi;
    f.decoders[1][3] = "PCM".into();
    rows[1] = rows[1]
        .replace("CurCodec=UNKNOWN", "CurCodec=PCM")
        .replace("SrcCodec=UNKNOWN", "SrcCodec=PCM")
        .replace("SrcSamplingRate=0", "SrcSamplingRate=48000");
    for slot in [1, 0] {
        let port = |f: &Frame| parked_pcm_port(f, "manager", true, 37);
        assert_eq!(port(&f), Some(1));
        assert_eq!(
            checked_requests(&f, [&rows[0], &rows[1]]).unwrap()[slot],
            "PCM"
        );
        assert_eq!(parked_pcm_port(&f, "manager", false, 37), None);
        assert_eq!(parked_pcm_port(&f, "home", true, 37), None);
        for i in 0..2 {
            let mut bad = f.clone();
            bad.decoders[i][1] = "1".into();
            assert!(port(&bad).is_none());
            let mut r = rows.clone();
            r[i] = r[i].replace("SrcBitrate=0", "SrcBitrate=1");
            assert!(checked_requests(&f, [&r[0], &r[1]]).is_err());
        }
        for (index, value) in [(2, "0"), (3, "DTS_HD"), (4, "6"), (5, "0")] {
            let mut bad = f.clone();
            bad.decoders[slot][index] = value.into();
            assert!(port(&bad).is_none());
        }
        f.decoders.swap(0, 1);
        rows.swap(0, 1);
    }
}
