use super::*;

#[test]
fn manager_only_accepts_release_with_existing_owner() {
    assert_eq!(quiet_port("manager", true, 37), Ok((1, false)));
    assert!(quiet_port("manager", true, 0).is_err());
    for owner in [0, 37] {
        assert!(quiet_port("manager", false, owner).is_err());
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
    let bound = |f: &Frame| stopped_port(f, "manager", true, 37);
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
        assert!(stopped_port(&frame, front, release, id).is_none());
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
        assert!(stopped_port(&frame, "manager", false, 37).is_none());
        assert!(stopped_port(&frame, "4", true, 37).is_none());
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
#[cfg(feature = "event-startup")]
#[test]
fn older_request_survives_polling_but_not_a_real_stream_boundary() {
    let mut l = Listener::new(Policy::FirstStream);
    let dts = input("DTS", "48000");
    assert_eq!(l.poll(70_000_000, &dts), Some((Some(48), 0)));
    assert_eq!(l.poll(700_000_000, &dts), Some((Some(48), 0)));
    assert!(l.poll(701_000_000, &input("NO_AUDIO", "0")).is_none());
    assert_eq!(l.poll(730_000_000, &dts), Some((Some(48), 701_000_000)));
}
fn input(codec: &str, rate: &str) -> [String; 6] {
    let (n, cts) = match codec {
        "DTS_HD" => ("20736", "468750"),
        "DTS" => ("5184", "468750"),
        _ => ("6144", "594000"),
    };
    ["1", "1", codec, rate, n, cts].map(String::from)
}
#[test]
fn listener_replays_two_measured_timelines() {
    // Captured times, format transitions and clock fields from the two
    // first-stream runs. Ordinary samples only supply a negative boundary.
    for (timeline, dts, rate, at, failed, code) in [
        (
            &[
                (2067544765, "NO_AUDIO", "0"),
                (2067997814, "PCM", "0"),
                (2068097999, "NO_AUDIO", "0"),
                (2068198211, "NO_AUDIO", "48000"),
                (2068398576, "PCM", "48000"),
                (2073743163, "NO_AUDIO", "48000"),
            ],
            "DTS",
            "48000",
            2073943484,
            2073977555,
            48,
        ),
        (
            &[
                (2170356560, "NO_AUDIO", "0"),
                (2170721407, "PCM", "0"),
                (2171623110, "NO_AUDIO", "48000"),
                (2171923559, "PCM", "48000"),
                (2229342762, "NO_AUDIO", "0"),
                (2229442940, "NO_AUDIO", "192000"),
            ],
            "DTS_HD",
            "192000",
            2229943703,
            2229956557,
            51,
        ),
    ] {
        let mut listener = Listener::new(Policy::FirstStream);
        for &(t, codec, hz) in timeline {
            assert!(listener.poll(t, &input(codec, hz)).is_none())
        }
        let frame = input(dts, rate);
        let (actual, floor) = listener.poll(at, &frame).unwrap();
        assert_eq!(actual, Some(code));
        assert!(floor < failed && floor >= timeline.last().unwrap().0);
        assert!(listener.poll(at + 50_000, &frame).is_none());
        assert!(listener.poll(at + 100_000, &frame).unwrap().1 < failed);
    }
}
#[test]
fn startup_with_a_preexisting_failure_and_a_later_input_switch() {
    for policy in [Policy::FirstStream, Policy::PowerOn] {
        let mut l = Listener::new(policy);
        let frame = input("DTS_HD", "192000");
        let at = 2_329_684_481;
        let rejected = 2_329_489_674;
        assert!(l.poll(at, &frame).unwrap().1 < rejected);
        l.boundary(at, ("1".to_string(), json!("same service")));
        l.boundary(at + 150_000, ("4".to_string(), json!("same service")));
        assert!(l.poll(at + 155_000, &frame).unwrap().1 > rejected);
        l.boundary(at + 300_000, ("4".to_string(), json!("new service")));
        assert!(l.poll(at + 320_000, &frame).unwrap().1 >= at + 300_000);
        l.poll(at + 400_000, &input("PCM", "48000"));
        let (next, floor) = l.poll(at + 520_000, &input("DTS", "48000")).unwrap();
        assert_eq!(next, Some(48));
        assert_eq!(floor, at + 400_000);
    }
}
#[test]
fn ordinary_audio_never_arms_first_stream_and_early_dts_bypasses_quiet_poll_delay() {
    for (codec, hz) in [
        ("NO_AUDIO", "0"),
        ("PCM", "48000"),
        ("TRUEHD", "192000"),
        ("AC3", "48000"),
        ("DTS_HD", "48000"),
        ("DTS", "192000"),
    ] {
        let f = input(codec, hz);
        let mut first = Listener::new(Policy::FirstStream);
        for i in 0..=21600 {
            assert!(first.poll(i * 1_000_000, &f).is_none())
        }
        let mut boot = Listener::new(Policy::PowerOn);
        assert_eq!(
            boot.poll(10_000_000, &f).is_some(),
            matches!(codec, "NO_AUDIO" | "PCM")
        );
        assert!(boot.poll(10_100_000, &f).is_none());
        assert_eq!(
            boot.poll(10_200_000, &input("DTS", "48000")),
            Some((Some(48), 10_100_000))
        );
    }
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
fn stopped_pcm_requires_two_bound_muted_slots_and_the_retiring_manager() {
    let frame = parked_manager_frame();
    let port = |f: &Frame| parked_pcm_port(f, "manager", true, 37);
    assert!(idle_state(&frame, 1).is_none());
    assert!(stopped_port(&frame, "manager", true, 37).is_none());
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
