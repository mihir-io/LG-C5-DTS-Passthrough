use super::*;

#[test]
fn manager_only_accepts_silent_release_with_existing_owner() {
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
