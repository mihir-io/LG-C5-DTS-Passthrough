use super::*;

const STOCK: &str = profile::EARLY;
const DTS: &str = "320f7f071507505706003d1ec05f7e07675400";

fn trial(
    p: usize,
    sink: usize,
    b: &[u8],
    before: &str,
    enable: bool,
    change: &str,
) -> Result<Option<Action>> {
    let mut menu =
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"});
    menu[format!("inputAudioFormatHDMI{p}")] = json!("bitstream");
    let mut state = json!({"audioDeviceType":"arc","arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]});
    let mut info = json!({"eARC":true,"arcHDMIPort":sink,"edidInfo":[{"port":p,"dynamicEdid":true,"SADs":before,"SADB":"835f0000"}]});
    let mut controls = json!({"data":[{"inputType":"hdmi","ctrlType":2,"inputPort":p,"sads":before,"sadb":"835f0000"}]});
    let mut links = [1; 4];
    match change {
        "unplugged" => links[p - 1] = 0,
        "pcm" => menu[format!("inputAudioFormatHDMI{p}")] = json!("pcm"),
        "arc" => state["arcActivation"] = json!("ARC"),
        "receiver" => state["advancedEarcCapability"][1]["hexSAD"] = json!("5f4401"),
        "off" => menu["eArcSupport"] = json!("off"),
        "optical" => menu["soundOutput"] = json!("external_optical"),
        "non_dynamic" => info["edidInfo"][0]["dynamicEdid"] = json!(false),
        "invalid" => controls["data"][0]["sadb"] = json!("83000000"),
        "duplicate" => controls["data"] = json!([{"inputPort":p},{"inputPort":p}]),
        _ => (),
    }
    let route = output(&state, &info, &menu, &links)?;
    let input = Inputs {
        menu: &menu,
        controls: &controls,
        info: &info,
        links,
        route: &route,
    };
    plan(&input, p, b, enable)
}

#[test]
fn reversible_edid_for_every_source_and_return_port() {
    for port in 1..=4 {
        for off in [128, 256] {
            let orig = edid::fixture(port, off, STOCK);
            let full = edid::fixture(port, off, DTS);
            for sink in 1..=4 {
                for cached in [STOCK, DTS] {
                    let on = trial(port, sink, &orig, cached, true, "").unwrap();
                    let back = trial(port, sink, &full, cached, false, "").unwrap();
                    if port == sink {
                        assert!(on.is_none());
                        assert_eq!(back.unwrap().edit.after, sha(&orig));
                        continue;
                    }
                    let a = on.unwrap();
                    let b = back.unwrap();
                    assert_eq!(a.edit.after, sha(&full));
                    assert_eq!(b.edit.after, sha(&orig));
                    assert_eq!(a.port, port);
                    assert_eq!(a.sink, sink);
                    assert!(trial(port, sink, &orig, cached, false, "")
                        .unwrap()
                        .is_none());
                    assert!(trial(port, sink, &full, cached, true, "")
                        .unwrap()
                        .is_none());
                }
            }
        }
    }
}

#[test]
fn measured_return_profile_has_its_own_dolby_descriptor() {
    let stock = "2c0f7f07150750570600670400";
    let hd = "320f7f071507505706003d1ec05f7e07670400";
    let before = edid::fixture(2, 128, hd);
    let after = edid::fixture(2, 128, stock);
    for cached in [hd, stock] {
        let a = trial(2, 2, &before, cached, false, "").unwrap().unwrap();
        assert_eq!(a.edit.target, stock);
        assert_eq!(a.edit.after, sha(&after));
        assert!(trial(2, 2, &after, cached, true, "").unwrap().is_none());
    }
    for change in [
        "unplugged",
        "pcm",
        "arc",
        "receiver",
        "off",
        "optical",
        "non_dynamic",
    ] {
        assert!(trial(2, 2, &before, hd, false, change).unwrap().is_none());
    }
    assert!(trial(2, 2, &before, DTS, false, "").is_err());
}

#[test]
fn no_publication_on_wrong_route_or_unrecognized_profile() {
    for (value, enable) in [(DTS, false), (STOCK, true)] {
        let mut b = edid::fixture(1, 128, value);
        for change in ["pcm", "arc", "receiver", "off", "optical", "non_dynamic"] {
            assert!(trial(1, 2, &b, value, enable, change).unwrap().is_none());
        }
        for change in ["duplicate", "invalid"] {
            assert!(trial(1, 2, &b, value, enable, change).is_err());
        }
        assert!(trial(1, 2, &b, "foreign", enable, "").is_err());
        assert!(trial(4, 2, &b, value, enable, "").is_err());
        b[159] ^= 1;
        assert!(trial(1, 2, &b, value, enable, "").is_err());
    }
}

#[test]
fn low_source_is_restore_only_and_must_stay_low() {
    let orig = edid::fixture(1, 128, STOCK);
    let mut b = edid::fixture(1, 128, DTS);
    assert!(trial(1, 2, &orig, STOCK, true, "unplugged")
        .unwrap()
        .is_none());
    let a = trial(1, 2, &b, DTS, false, "unplugged").unwrap().unwrap();
    assert_eq!(a.edit.after, sha(&orig));
    assert!(same_source(&a, false, [0, 1]));
    assert!(!same_source(&a, true, [0, 1]));
    assert!(!same_source(&a, false, [1, 1]));
    assert!(!same_source(&a, false, [0, 0]));
    let connected = trial(1, 2, &b, DTS, false, "").unwrap().unwrap();
    assert!(!same_source(&connected, false, [0, 1]));
    assert!(trial(1, 2, &b, "foreign", false, "unplugged").is_err());
    assert!(trial(4, 2, &b, DTS, false, "unplugged").is_err());
    b[159] ^= 1;
    assert!(trial(1, 2, &b, DTS, false, "unplugged").is_err());
}

#[test]
fn restore_plans_every_stale_socket_including_unpowered_sources_before_earc() {
    let mut menu =
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"});
    let state = json!({"audioDeviceType":"arc","arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]});
    let mut info = json!({"eARC":true,"edidInfo":[]});
    let mut records = json!({"data":[]});
    // Even a clean socket can have stale DTS rows in both service caches.
    for p in 1..=4 {
        menu[format!("inputAudioFormatHDMI{p}")] = json!("bitstream");
        records["data"].as_array_mut().unwrap().push(
            json!({"inputType":"hdmi","ctrlType":2,"inputPort":p,"sads":DTS,"sadb":"835f0000"}),
        );
        info["edidInfo"]
            .as_array_mut()
            .unwrap()
            .push(json!({"port":p,"dynamicEdid":true,"SADs":DTS,"SADB":"835f0000"}));
    }
    for sink in 1..=4 {
        info["arcHDMIPort"] = json!(sink);
        for mask in 0..16 {
            let links = std::array::from_fn(|i| ((mask >> i) & 1) as u8);
            let route = output(&state, &info, &menu, &links).unwrap();
            let inputs = Inputs {
                menu: &menu,
                controls: &records,
                info: &info,
                links,
                route: &route,
            };
            if links[sink - 1] == 0 {
                assert!(
                    plan_inputs(&inputs, false, |_| panic!("missing return link"))
                        .unwrap()
                        .is_empty()
                );
                continue;
            }
            let on = plan_inputs(&inputs, true, |p| {
                assert_ne!(p, sink);
                assert_eq!(links[p - 1], 1);
                Ok(edid::fixture(p, 128, STOCK))
            })
            .unwrap();
            assert_eq!(on.len(), links.iter().filter(|&&x| x == 1).count() - 1);
            for stale in 0..16 {
                let mut images: [Vec<u8>; 4] = std::array::from_fn(|i| {
                    edid::fixture(
                        i + 1,
                        if i % 2 == 0 { 128 } else { 256 },
                        if stale & (1 << i) == 0 { STOCK } else { DTS },
                    )
                });
                let mut targets: Targets = [const { None }; 4];
                let mut order = vec![];
                loop {
                    let changes =
                        plan_inputs(&inputs, false, |p| Ok(images[p - 1].clone())).unwrap();
                    let Some(a) = changes.first() else { break };
                    let i = a.port - 1;
                    assert!(targets[i].is_none());
                    if a.port == sink {
                        assert_eq!(changes.len(), 1);
                    } else {
                        assert!(same_source(a, false, [links[i], 1]));
                    }
                    assert_eq!(sha(&images[i]), a.edit.before);
                    images[i] = edid::build(a.port, &images[i], Offer::Stock).unwrap().1;
                    targets[i] = Some(a.edit.after.clone());
                    order.push(a.port);
                }
                let mut expected: Vec<usize> =
                    (1..=4).filter(|p| stale & (1 << (p - 1)) != 0).collect();
                expected.sort_by_key(|&p| p == sink);
                assert_eq!(order, expected);
                verify_offers(&targets, |p| Ok(images[p - 1].clone())).unwrap();
            }
        }
    }
}

#[test]
fn restore_reads_every_socket_even_when_nothing_is_eligible() {
    let none: Targets = [const { None }; 4];
    let stock = |p| edid::fixture(p, 128, STOCK);
    let mut visits = vec![];
    let verified = verify_offers(&none, |p| {
        visits.push(p);
        Ok(stock(p))
    })
    .unwrap();
    assert_eq!(visits, [1, 2, 3, 4]);
    for p in 1..=4 {
        let mut targets = none.clone();
        targets[p - 1] = Some(verified[p - 1].clone());
        assert!(verify_offers(&targets, |port| Ok(stock(port))).is_ok());
        for value in [DTS, "2f0f7f071507505706003d04c0675400"] {
            let stale = edid::fixture(p, 128, value);
            assert!(verify_offers(&none, |port| Ok(if port == p {
                stale.clone()
            } else {
                stock(port)
            }))
            .is_err());
        }
        // A different valid, DTS-free profile is not a verified write.
        assert!(verify_offers(&targets, |port| Ok(edid::fixture(port, 256, STOCK))).is_err());
        assert!(verify_offers(&none, |port| if port == p {
            Err("no EDID")
        } else {
            Ok(stock(port))
        })
        .is_err());
        assert!(verify_offers(&none, |port| {
            let mut b = stock(port);
            if p == port {
                b[159] ^= 1;
            }
            Ok(b)
        })
        .is_err());
    }
}

#[test]
fn replay_verified_source_republication_and_late_convergence() {
    for port in 1..=4 {
        let sink = port % 4 + 1;
        let stale = edid::fixture(port, 128, DTS);
        let a = trial(port, sink, &stale, STOCK, false, "")
            .unwrap()
            .unwrap();
        let mut writes = Writes::default();
        assert!(writes.allow(&a, false));
        writes.verified(&a);
        assert!(!writes.allow(&a, true));
        let mut other = a.clone();
        other.source_level = 0;
        assert!(!writes.allow(&other, false));
        other = a.clone();
        other.sink = port;
        assert!(!writes.allow(&other, false));
        other = a.clone();
        other.edit.before = "another image".into();
        assert!(!writes.allow(&other, false));
        let stock = edid::build(port, &stale, Offer::Stock).unwrap().1;
        let expected = Some(a.edit.after.clone());
        assert!(stock_digest(port, &stale, &expected).is_err());
        assert!(stock_digest(port, &stock[..90], &expected).is_err());
        assert!(stock_digest(port, &stock, &expected).is_ok());
        assert!(writes.allow(&a, false));
        writes.verified(&a);
        assert!(!writes.allow(&a, false));
    }
}

#[test]
fn restore_all_live_offers_and_verify_full_images_before_completion() {
    for sink in 1..=4 {
        for mask in 0..16 {
            let mut targets: Targets = [const { None }; 4];
            let mut images: [Vec<u8>; 4] = std::array::from_fn(|i| {
                edid::fixture(i + 1, 128, if mask & (1 << i) == 0 { STOCK } else { DTS })
            });
            for (i, image) in images.iter_mut().enumerate() {
                let p = i + 1;
                if let Some(a) = trial(p, sink, image, STOCK, false, "").unwrap() {
                    targets[i] = Some(a.edit.after);
                    *image = edid::build(p, image, Offer::Stock).unwrap().1;
                }
            }
            let result = verify_offers(&targets, |p| Ok(images[p - 1].clone()));
            assert!(result.is_ok());
        }
    }
}
