use super::*;
#[test]
fn exact_lg_transition_only_on_the_unused_socket() {
    assert!(disconnected_offer(STOCK4, NATIVE4, 0));
    assert!(!disconnected_offer(STOCK4, NATIVE4, 1));
    assert!(!disconnected_offer(idle::SELECTED4, NATIVE4, 0));
    assert!(!disconnected_offer(STOCK4, profile::NEW3, 0));
    assert!(!disconnected_offer(STOCK4, "", 0));
}
pub(in crate::device::driver::late) fn release_states(f: &Frame) {
    let mut x = f.clone();
    assert_eq!(idle_state(&x, 3), None);
    x.hdmi[2] = "NO_AUDIO".into();
    assert_eq!(idle_state(&x, 3), Some(Idle::Silent));
    x.decoders[0][1] = "1".into();
    assert_eq!(idle_state(&x, 3), None);
    x.hdmi[2] = "PCM".into();
    assert_eq!(idle_state(&x, 3), None);
    x.decoders[0][2] = "0".into();
    x.decoders[0][3] = "PCM".into();
    assert_eq!(idle_state(&x, 3), Some(Idle::Pcm(0)));
    assert_eq!(idle_state(&x, 1), None);
    let mut pcm = x.clone();
    pcm.hdmi[3] = "48000".into();
    pcm.decoders[0][4] = "2".into();
    assert_eq!(pcm.fixture_pcm(), None);
    pcm.decoders[0][0] = "HDMI_PORT3".into();
    assert_eq!(pcm.fixture_pcm(), Some(0));
    pcm.decoders.swap(0, 1);
    assert_eq!(pcm.fixture_pcm(), Some(1));
    pcm.decoders[0][1] = "1".into();
    assert_eq!(pcm.fixture_pcm(), None);
    pcm.decoders[0][1] = "0".into();
    pcm.decoders[1][2] = "1".into();
    assert_eq!(pcm.fixture_pcm(), None);
    x.decoders[1][1] = "1".into();
    assert_eq!(idle_state(&x, 3), None);
}
const LOG:&str="[ 1.000000] other\n[ 3.200010] alsadec ERR (03163:09369) alsa_decoder_codec 1910: codec 48 (DTS) is not suppported\n[ 3.200070] alsadec ERR (03163:09369) alsa_decoder_start 2223: audio decoder codec is not setted, index 0 .";
#[test]
fn exact_service_task_and_stream() {
    let event = |s: &str| rejection_time(s, 2_000_000, 4_000_000, 3163, 0, 48);
    assert_eq!(event(LOG), Some(3_200_070));
    for x in [
        LOG.replace("03163", "04000"),
        LOG.replacen("09369", "00222", 1),
        LOG.replace("index 0", "index 1"),
        LOG.replace("3.200070", "3.400000"),
        LOG.replace("3.200070", "3.200009"),
        LOG.replace("48 (DTS)", "51 (DTS_HD)"),
        LOG.replace("1.000000", "2.900000"),
        format!("{LOG}\n[ 3.400000] (03163:12345) alsa_decoder_stop"),
    ] {
        assert_eq!(event(&x), None);
    }
    assert_eq!(
        event(&format!(
            "{LOG}\n[ 3.400000] (03700:12345) alsa_decoder_start"
        )),
        Some(3_200_070)
    );
    assert_eq!(
        rejection_time(
            &LOG.replace("48 (DTS)", "51 (DTS_HD)")
                .replace("index 0", "index 1"),
            2_000_000,
            4_000_000,
            3163,
            1,
            51
        ),
        Some(3_200_070)
    );
}
#[test]
fn final_observation_is_not_a_new_activation() {
    let end = 25_200_071;
    let observe = |log: &str| evidence::latest_pair(log, 2_000_000, end, 3163, 0, 48);
    assert_eq!(observe(LOG), Some(3_200_070));
    assert_eq!(rejection_time(LOG, 2_000_000, end, 3163, 0, 48), None);
    assert_eq!(
        rejection_time(LOG, 2_000_000, end - 1, 3163, 0, 48),
        Some(3_200_070)
    );
    assert_eq!(
        observe(&format!(
            "{LOG}\n[ 25.000000] (03163:09369) alsa_decoder_stop"
        )),
        None
    );
    assert_eq!(observe(&LOG.replace("1.000000", "3.000000")), None);
}
#[test]
fn incomplete_old_or_future_event() {
    for (start, end) in [
        (3_200_010, 3_400_000),
        (2_000_000, 3_200_050),
        (2_000_000, 26_000_000),
        (5_000_000, 2_000_000),
    ] {
        assert_eq!(rejection_time(LOG, start, end, 3163, 0, 48), None);
    }
}
#[test]
fn counters_on_one_socket() {
    let s = [
        "PKTDEC_AUDIF_RCV_IRQ",
        "PKTDEC_AVIIF_RCV_IRQ",
        "AUD_FMT_CHG_IRQ",
        "AUDCLK_OFF_CHG_IRQ",
        "AUD_MUTE_IRQ",
        "AUDPLL_LOCK_STABLE_CHG_IRQ",
    ]
    .iter()
    .enumerate()
    .map(|(i, k)| format!("Port [3] : ISR TYPE[{}] [{k}] = [{}]\n", 107 + i, 900 + i))
    .collect::<String>();
    assert_eq!(
        Link::parse(&s, 3),
        Ok(Link {
            audio: 900,
            video: 901,
            generation: [902, 903, 904, 905]
        })
    );
    assert!(Link::parse(&s, 1).is_err());
    for x in [
        s.replace("900", "-1"),
        s.replace("900", "4294967296"),
        s.replace("905", ""),
        s.repeat(2),
        s.replacen("Port [3]", "Port [2]", 1),
    ] {
        assert!(Link::parse(&x, 3).is_err());
    }
}
#[test]
fn both_counters_advance_without_relock() {
    let a = Link {
        audio: 100,
        video: 150,
        generation: [9, 1, 0, 7],
    };
    let b = Link {
        audio: 103,
        video: 154,
        ..a
    };
    assert!(a.advances(b, 125_000));
    for x in [
        a,
        Link { audio: 100, ..b },
        Link { video: 150, ..b },
        Link { audio: 99, ..b },
        Link { audio: 10000, ..b },
    ] {
        assert!(!a.advances(x, 125_000));
    }
    for i in 0..4 {
        let mut c = b;
        c.generation[i] += 1;
        assert!(!a.advances(c, 125_000));
    }
    assert!(!a.advances(b, 1_000));
    assert!(!a.advances(b, 501_000));
}
