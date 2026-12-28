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
    for condition in ["no_sink", "malformed", "ambiguous", "speaker"] {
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

#[test]
fn low_link_can_be_repaired_without_pulsing_an_unconnected_source() {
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
                if route == Route::Earc && measured && mode == "bitstream" {
                    let a = change(&inputs, 3, 2, &live, true).unwrap().unwrap();
                    assert_eq!(a.source_level, 0);
                    assert_eq!(a.edit.target, FULL);
                }
                // Dynamic ARC and built-in optical require their own templates.
                if matches!(route, Route::Arc | Route::Optical) {
                    continue;
                }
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

// Same planner and scan as the device. No dependency on a TV, LS2 or HDMI.
fn policy() -> Policy {
    Policy {
        menu: json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on",
     "inputAudioFormatHDMI1":"bitstream","inputAudioFormatHDMI2":"bitstream","inputAudioFormatHDMI3":"bitstream","inputAudioFormatHDMI4":"bitstream"}),
        state: json!({"arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]}),
    }
}
fn environment(p: &Policy) -> Result<RouteInfo> {
    let controls:Vec<_>=(1..=4).map(|i|json!({"inputPort":i,"inputType":"hdmi","sads":FULL,"sadb":"835f0000","ctrlType":2})).collect();
    let info: Vec<_> = (1..=4)
        .map(|i| json!({"port":i,"dynamicEdid":true,"SADs":FULL,"SADB":"835f0000"}))
        .collect();
    Ok(RouteInfo {
        menu: p.menu.clone(),
        info: json!({"arcHDMIPort":2,"eARC":true,"edidInfo":info}),
        records: json!({"data":controls}),
        links: [1, 1, 1, 0],
        route: sink_output(Route::Earc, 2),
        sink: 2,
    })
}
#[test]
fn failed_boot_withdraws_stale_offers_and_preserves_the_return_link() {
    let ctx = environment(&policy()).unwrap();
    for port in 1..=4 {
        let current = edid::fixture(port, 128, FULL);
        let action = withdrawal(&ctx, port, &current).unwrap();
        if port == 2 {
            assert!(action.is_none());
        } else {
            let a = action.unwrap();
            assert_eq!(a.port, port);
            assert_eq!(
                a.edit.after,
                sha(&edid::build(port, &current, Offer::Stock).unwrap().1)
            );
            assert!(
                withdrawal(&ctx, port, &edid::fixture(port, 128, profile::EARLY))
                    .unwrap()
                    .is_none()
            );
        }
    }
}
#[test]
fn simultaneous_regressions_are_repaired_even_past_an_unreadable_port() {
    let mut check = InputsCheck::default();
    let mut seen = Vec::new();
    let images = read_all(|port| {
        seen.push(port);
        if port == 1 {
            return Err("read failed");
        }
        Ok(edid::fixture(
            port,
            128,
            if port == 3 { CORE } else { profile::EARLY },
        ))
    });
    assert_eq!(seen, vec![1, 2, 3, 4]);
    for pass in 0..2 {
        let mut fixes = Vec::new();
        assert!(!check
            .review(
                &images,
                1,
                policy(),
                environment,
                |a, pulse| {
                    assert_eq!(a.edit.target, FULL);
                    fixes.push((a.port, reserve(pulse, a)));
                    Err("reply missing")
                },
                |_, _| panic!()
            )
            .unwrap());
        assert_eq!(fixes, vec![(3, pass == 0), (4, false)]);
        assert!(check.clean.is_none());
    }
}
#[test]
fn unchanged_is_read_only_and_each_new_loss_is_fixed_immediately() {
    let mut check = InputsCheck::default();
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    let mut stale = good.clone();
    stale[0] = Ok(edid::fixture(1, 256, profile::EARLY));
    for _ in 0..4 {
        assert!(!observe(&mut check, &good).unwrap());
        assert!(observe(&mut check, &good).unwrap());
        check
            .review(
                &good,
                1,
                policy(),
                |_| panic!("unnecessary control reads"),
                |_, _| panic!(),
                |_, _| panic!("cached proof should be enough"),
            )
            .unwrap();
        let mut repaired = false;
        check
            .review(
                &stale,
                1,
                policy(),
                environment,
                |a, pulse| {
                    assert_eq!(a.port, 1);
                    assert!(reserve(pulse, a));
                    repaired = true;
                    Ok(())
                },
                |_, _| panic!(),
            )
            .unwrap();
        assert!(repaired);
    }
    assert!(!observe(&mut check, &good).unwrap());
    assert!(observe(&mut check, &good).unwrap());
    let mut pcm = policy();
    pcm.menu["inputAudioFormatHDMI3"] = json!("pcm");
    let mut edited = Vec::new();
    check
        .review(
            &good,
            1,
            pcm,
            environment,
            |a, _| {
                edited.push(a.port);
                Ok(())
            },
            |_, _| panic!(),
        )
        .unwrap();
    assert_eq!(edited, vec![3]);
}
#[test]
fn all_four_eligible_when_optical_has_no_return_link() {
    for n in 1..=4 {
        let b = edid::fixture(n, 128, OPT);
        let edit = case(n, 2, Route::Optical, &b, "bitstream", "", "")
            .unwrap()
            .unwrap();
        assert_eq!(edit.edit.target, "2f0957071507505707013d04c0670407");
        let mut menu = json!({"soundOutput":"external_optical"});
        menu[format!("inputAudioFormatHDMI{n}")] = json!("bitstream");
        let inputs = Inputs {
            menu: &menu,
            route: &sink_output(Route::Optical, 2),
            links: [0; 4],
            info: &json!({"arcHDMIPort":2}),
            controls: &json!({"data":[{"inputType":"hdmi","inputPort":n,"ctrlType":1,"sads":"","sadb":""}]}),
        };
        let rollback = withdraw(&inputs, n, &edid::fixture(n, 128, &edit.edit.target))
            .unwrap()
            .unwrap();
        assert!(rollback.builtin && rollback.optical && rollback.source_level == 0);
        assert_eq!(
            rollback.edit.after,
            sha(&edid::fixture(n, 128, "2c095707150750570701670407"))
        );
    }
}
#[test]
#[ignore = "offline scan cost measurement"]
fn clean_scan_benchmark() {
    use std::time::Instant;
    let raw: [String; 4] = std::array::from_fn(|i| {
        edid::fixture(i + 1, 256, FULL)
            .as_chunks::<16>()
            .0
            .iter()
            .enumerate()
            .map(|(i, row)| {
                format!(
                    "[0x{i:02x}] | {}\n",
                    row.iter()
                        .map(|n| format!("[0x{n:02x}]"))
                        .collect::<String>()
                )
            })
            .collect()
    });
    let mut check = InputsCheck::default();
    let mut reviews = 0;
    let begin = Instant::now();
    let rounds = 2000;
    for _ in 0..rounds {
        let edids = read_all(|i| edid_bytes(std::hint::black_box(&raw[i - 1])));
        check
            .review(
                &edids,
                1,
                policy(),
                |p| {
                    reviews += 1;
                    environment(p)
                },
                |_, _| panic!("clean scan attempted write"),
                |_, _| Ok(()),
            )
            .unwrap();
    }
    let elapsed = begin.elapsed();
    assert_eq!(reviews, 2);
    println!(
        "{rounds} four-port scans, {reviews} control reviews, no writes, {} us/scan (no device I/O)",
        elapsed.as_micros() as f64 / rounds as f64
    );
}

fn observe(worker: &mut InputsCheck, images: &Images) -> Result<bool> {
    worker.review(
        images,
        1,
        policy(),
        environment,
        |_, _| panic!("unexpected write"),
        |_, _| Ok(()),
    )
}

#[test]
fn lost_reply_and_reversion_cannot_repeat_a_reset_before_whole_system_proof() {
    let mut worker = InputsCheck::default();
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    let mut stale = good.clone();
    stale[2] = Ok(edid::fixture(3, 256, CORE));
    let mut pulses = Vec::new();
    for n in 0..8 {
        let mut replay = stale.clone();
        if n == 3 {
            replay[2] = Ok(edid::fixture(3, 256, profile::EARLY));
        }
        let done = worker
            .review(
                &replay,
                1,
                policy(),
                environment,
                |a, sent| {
                    assert_eq!(a.port, 3);
                    pulses.push(reserve(sent, a));
                    if n == 1 {
                        Err("lost reply")
                    } else {
                        Ok(())
                    }
                },
                |_, _| panic!(),
            )
            .unwrap();
        assert!(!done);
        assert!(!observe(&mut worker, &good).unwrap());
        if n == 4 {
            worker.invalidate();
        }
    }
    assert_eq!(
        pulses,
        vec![true, false, false, false, false, false, false, false]
    );
    assert!(observe(&mut worker, &good).unwrap());
    assert_eq!(worker.pulse, [false; 4]);
}
#[test]
fn interrupted_verification_cannot_reuse_a_good_sample() {
    let mut worker = InputsCheck::default();
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    for port in 0..4 {
        worker.invalidate();
        assert!(!observe(&mut worker, &good).unwrap());
        let mut broken = good.clone();
        broken[port] = Err("port unavailable");
        assert!(!observe(&mut worker, &broken).unwrap());
        assert!(!observe(&mut worker, &good).unwrap());
        assert!(worker
            .review(
                &good,
                1,
                policy(),
                environment,
                |_, _| panic!(),
                |_, _| Err("driver changed")
            )
            .is_err());
        assert!(!observe(&mut worker, &good).unwrap());
        assert!(observe(&mut worker, &good).unwrap());
    }
}
#[test]
fn ownership_links_and_receiver_changes_each_restart_confirmation() {
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    for change in 0..4 {
        let mut worker = InputsCheck::default();
        assert!(!observe(&mut worker, &good).unwrap());
        let mut p = policy();
        if change == 0 {
            p.state["advancedEarcCapability"][0]["hexSAD"] = json!("3d1fc0");
        }
        let id = if change == 1 { 2 } else { 1 };
        assert!(!worker
            .review(
                &good,
                id,
                p,
                |p| {
                    let mut ctx = environment(p)?;
                    if change == 2 {
                        ctx.links[3] = 1;
                    }
                    if change == 3 {
                        ctx.route.receiver.hd_present = true;
                    }
                    Ok(ctx)
                },
                |_, _| panic!(),
                |_, _| Ok(())
            )
            .unwrap());
        assert!(!observe(&mut worker, &good).unwrap());
        assert!(observe(&mut worker, &good).unwrap());
    }
}
#[test]
fn no_repair_or_success_during_interrupted_return_negotiation() {
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    let mut worker = InputsCheck::default();
    assert!(!observe(&mut worker, &good).unwrap());
    for failure in 0..6 {
        let mut p = policy();
        if failure == 0 {
            p.state["advancedEarcCapability"] = json!([]);
        }
        assert!(worker
            .review(
                &good,
                1,
                p,
                |p| {
                    let mut ctx = environment(p)?;
                    match failure {
                        1 => ctx.route = sink_output(Route::Suspend, 2),
                        2 => ctx.links[1] = 0,
                        3 => ctx.route = sink_output(Route::Arc, 2),
                        4 => return Err("temporarily unreadable"),
                        5 => ctx.links[2] = 2,
                        _ => (),
                    }
                    Ok(ctx)
                },
                |_, _| panic!("must not pulse"),
                |_, _| panic!()
            )
            .is_err());
        assert!(worker.clean.is_none() && worker.candidate.is_none());
    }
    assert!(!observe(&mut worker, &good).unwrap());
    assert!(observe(&mut worker, &good).unwrap());
}
#[test]
fn transmitter_must_agree_with_selected_route() {
    for route in [Route::Earc, Route::Arc, Route::Optical, Route::Suspend] {
        for (active, arc, earc, light) in [
            (Route::Earc, 0, "On", 0),
            (Route::Arc, 1, "Off", 0),
            (Route::Optical, 0, "Off", 1),
        ] {
            let log=format!("[ARC]\nArcOnOff={arc}\n[EARC]\nEArcOnOff={earc}\n[OPTIC]\nOpen=1\nConnect=1\nLight={light}\n");
            assert_eq!(transmitter(route, &log).is_ok(), active == route);
        }
        assert!(transmitter(route, "").is_err());
    }
}

#[test]
fn a_clocked_dts_stream_needs_live_passthrough_at_the_selected_output() {
    for route in [Route::Earc, Route::Arc, Route::Optical] {
        let section = if route == Route::Optical {
            "[OPTIC]"
        } else {
            "[ARC]"
        };
        let output = format!("{section}\nOpen=1\nConnect=1\nMute=0\nOutputCodec=Pass-Through\n");
        assert!(verify_stream(route, "DTS", &output).is_ok());
        assert_eq!(
            verify_stream(route, "DTS_HD", &output).is_ok(),
            route == Route::Earc
        );
        for (key, bad) in [
            ("Open=1", "Open=0"),
            ("Connect=1", "Connect=0"),
            ("Mute=0", "Mute=1"),
            ("Pass-Through", "PCM"),
        ] {
            assert!(verify_stream(route, "DTS", &output.replace(key, bad)).is_err());
        }
    }
}
#[test]
fn optical_and_explicit_arc_can_retarget_an_unfinished_earc_repair() {
    let core = read_all(|p| Ok(edid::fixture(p, 256, CORE)));
    let good = read_all(|p| Ok(edid::fixture(p, 256, FULL)));
    for route in [Route::Optical, Route::Arc] {
        let mut worker = InputsCheck::default();
        assert!(!observe(&mut worker, &good).unwrap());
        for verified in [false, true] {
            let mut p = policy();
            if route == Route::Arc {
                p.menu["eArcSupport"] = json!("off");
                p.state = json!({"arcActivation":"ARC"});
            } else {
                p.menu["soundOutput"] = json!("external_optical");
                p.state = Value::Null;
            }
            let ready = worker
                .review(
                    &core,
                    1,
                    p,
                    |p| {
                        let mut ctx = environment(p)?;
                        ctx.route = sink_output(route, 2);
                        Ok(ctx)
                    },
                    |_, _| panic!("unexpected write"),
                    |_, _| Ok(()),
                )
                .unwrap();
            assert_eq!(ready, verified);
        }
    }
}
#[test]
fn active_return_requires_readable_profile_and_is_never_pulsed() {
    let mut worker = InputsCheck::default();
    let good = read_all(|p| Ok(edid::fixture(p, 256, if p == 2 { CORE } else { FULL })));
    let mut pending = good.clone();
    pending[1] = Err("bad checksum");
    for _ in 0..5 {
        assert!(!observe(&mut worker, &pending).unwrap());
    }
    assert!(!observe(&mut worker, &good).unwrap());
    assert!(observe(&mut worker, &good).unwrap());
    assert!(!worker.pulse[1]);
}
