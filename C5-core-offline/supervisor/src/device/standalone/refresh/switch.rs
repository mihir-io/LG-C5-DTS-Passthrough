//! Explicit foreground enable/disable only. Never run this from a poll.
use super::*;

fn batch(
    inputs: &Inputs<'_>,
    enable: bool,
    mut read: impl FnMut(usize) -> Result<Vec<u8>>,
) -> Result<Vec<Action>> {
    let sink = inputs.info["arcHDMIPort"]
        .as_u64()
        .filter(|p| (1..=4).contains(p))
        .ok_or("unknown return port")? as usize;
    check(
        (qualified(inputs.route) && inputs.route.sink == Some(sink) && inputs.links[sink - 1] == 1)
            || (!enable && inputs.route.route == Route::Optical),
        "unverified HDMI route",
    )?;
    // Plan the entire set first so one bad input cannot cause three needless interruptions.
    let mut work = Vec::with_capacity(4);
    for p in 1..=4 {
        work.push(inputs::forced(inputs, p, sink, &read(p)?, enable)?);
    }
    work.sort_by_key(|a| a.port == sink);
    Ok(work)
}

fn snapshot(enable: bool) -> Result<Plan> {
    context(enable)?;
    inputs::active()?;
    let menu = menu_all()?;
    let links = levels()?;
    let state = luna("state", json!({}))?;
    let info = luna("info", json!({}))?;
    let route = output(&state, &info, &menu, &links)?;
    let records = controls()?;
    let inputs = Inputs {
        menu: &menu,
        controls: &records,
        info: &info,
        links,
        route: &route,
    };
    let changes = batch(&inputs, enable, image)?;
    let generation = inputs.generation(&state, &services()?);
    check(
        links == levels()? && menu == menu_all()?,
        "HDMI refresh changed",
    )?;
    context(enable)?;
    Ok(Plan {
        generation,
        changes,
    })
}
fn stable_plan(enable: bool) -> Result<Plan> {
    let deadline = now() + 4_000_000;
    let mut stable = Tracker::default();
    loop {
        match snapshot(enable) {
            Ok(p) => {
                if stable.see(now(), p.clone()) {
                    return Ok(p);
                }
            }
            Err(e) => {
                syslog::reason("switch_wait", e);
                stable.invalidate();
                context(enable)?;
            }
        }
        check(now() < deadline, "HDMI profiles unavailable")?;
        sleep(200);
    }
}

// HPD on one connector can change another connector's 5 V reading or
// selector. Retry observations only. Never replay a verified HPD as a
// side effect of waiting, and never publish using a stale preimage.
fn next_input(
    a: &Action,
    first: Result<Plan>,
    retry: impl FnOnce() -> Result<Plan>,
) -> Result<Action> {
    let pick = |p: Plan| p.changes.into_iter().find(|item| item.port == a.port);
    if first.ok().and_then(pick).as_ref() == Some(a) {
        return Ok(a.clone());
    }
    let fresh = pick(retry()?).ok_or("missing HDMI input")?;
    check(
        fresh.sink == a.sink
            && fresh.optical == a.optical
            && fresh.edit.after == a.edit.after
            && fresh.edit.target == a.edit.target,
        "HDMI target changed",
    )?;
    Ok(fresh)
}

fn verify(actions: &[Action], seen: &[String; 4]) -> Result<()> {
    let mut done = [false; 4];
    for a in actions {
        check(
            (1..=4).contains(&a.port) && !done[a.port - 1] && seen[a.port - 1] == a.edit.after,
            "HDMI switch not confirmed",
        )?;
        done[a.port - 1] = true;
    }
    check(done == [true; 4], "incomplete HDMI switch")
}

pub(in crate::device) fn switch_all(lock: &Locked, enable: bool) -> Result<()> {
    let prior = lock.return_check().map_err(|_| return_audio::PENDING)?;
    if let Some(bytes) = prior {
        check(!enable, "eARC restoration pending")?;
        if !return_audio::resume_pulse(lock, &bytes)? {
            return restore_installed(lock);
        }
    }
    // Preserve the existing recovery path if the user has changed outputs
    // to an unqualified route. Do not force a blind ARC reset.
    if !enable {
        let menu = menu_all()?;
        let route = output(
            &luna("state", json!({}))?,
            &luna("info", json!({}))?,
            &menu,
            &levels()?,
        )?;
        if !qualified(&route) && route.route != Route::Optical {
            syslog::reason("switch_wait", "unverified return route");
            return restore_installed(lock);
        }
    }
    let plan = stable_plan(enable)?;
    // The return port is last. While LG re-establishes that link we can
    // begin collecting read-only stability evidence, never commit it here.
    let mut stable = Tracker::default();
    for a in &plan.changes {
        let fresh = next_input(
            a,
            snapshot(enable).inspect_err(|e| syslog::reason("switch_resample", e)),
            || stable_plan(enable),
        )?;
        let a = &fresh;
        inputs::active()?;
        if a.port == a.sink && !a.optical {
            return_audio::pulse(lock, a, enable, &mut stable)?;
        } else {
            check(
                edid(a.port)? == a.edit.before,
                "HDMI refresh preimage changed",
            )?;
            send_profile(a, enable)?;
        }
    }
    // Re-read across the whole set *after* the return link re-negotiates.
    // Previously verified siblings can change during that negotiation.
    // A second write plan would re-authorize the operation against LG's
    // mutable template cache. Verify the actual four hardware digests instead.
    let end = now() + 4_000_000;
    loop {
        inputs::active()?;
        let state = ports()?;
        if let Err(e) = verify(&plan.changes, &state) {
            // LG may return a previously selected input to the built-in
            // stereo profile after our exact write was acknowledged. Accept
            // only a fresh validated *stock* plan with no changes pending.
            check(!enable, e)?;
            let stock = stable_plan(false)?;
            check(
                stock.changes.iter().all(|x| x.edit.unchanged())
                    && stock.changes.last().map(|x| x.sink) == plan.changes.last().map(|x| x.sink),
                e,
            )?;
            let live = ports()?;
            verify(&stock.changes, &live)?;
            verify_restored()?;
            syslog::detail("switch_regenerated", format_args!("enable=0 ports=4"));
            break;
        }
        context(enable)?;
        if stable.see(now(), state) {
            break;
        }
        check(now() < end, "HDMI switch not confirmed")?;
        sleep(210);
    }
    context(enable)?;
    if !enable {
        verify_restored()?;
    }
    syslog::detail(
        "switch_verified",
        format_args!("enable={} ports=4", u8::from(enable)),
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn run(sink: usize, enable: bool, variant: &str) -> Result<Vec<Action>> {
        let mut menu = json!({});
        let mut info = json!({"arcHDMIPort":sink,"edidInfo":[]});
        let mut ctrl = json!({"data":[],"deviceInfo":[]});
        let mut links = [0; 4];
        links[sink - 1] = 1;
        let out = Output {
            route: Route::Earc,
            sink: Some(sink),
            receiver: Receiver {
                measured_pair: true,
                ..Receiver::default()
            },
            core: true,
            hd: true,
            confirmed: true,
        };
        for p in 1..=4 {
            menu[format!("inputAudioFormatHDMI{p}")] = json!(if variant == "pcm" && p != sink {
                "pcm"
            } else {
                "bitstream"
            });
            let stock = if p == 3 {
                profile::EARLY
            } else {
                "2c0f7f07150750570600670400"
            };
            let stock = if variant == "builtin_cache" && p != 3 {
                "320f7f071507505706003d1ec05f7e07670400"
            } else {
                stock
            };
            let mut template = json!({"inputPort":p,"inputType":"hdmi","outputType":"external_arc","dynamicEdid":true,"SADs":stock,"SADB":"835f0000"});
            info["edidInfo"].as_array_mut().unwrap().push(json!({"port":p,"inputType":"hdmi","dynamicEdid":true,"SADs":stock,"SADB":"835f0000"}));
            if p == sink || p == 3 {
                let live = json!({"inputPort":p,"inputType":"hdmi","ctrlType":2,"sads":stock,"sadb":"835f0000"});
                ctrl["data"].as_array_mut().unwrap().push(live.clone());
                if variant == "duplicate_live" {
                    ctrl["data"].as_array_mut().unwrap().push(live);
                }
            }
            if variant.starts_with("builtin") && p != sink && p != 3 {
                ctrl["deviceInfo"].as_array_mut().unwrap().push(json!({"inputPort":p,"outputType":"dont_care","inputType":"hdmi","dynamicEdid":false,"SADs":"","SADB":""}));
            }
            if p == 4 {
                match variant {
                    "duplicate" => ctrl["deviceInfo"]
                        .as_array_mut()
                        .unwrap()
                        .push(template.clone()),
                    "different" => template["SADB"] = json!("wrong"),
                    "wrong" => template["outputType"] = json!("wow_cast"),
                    "missing" => continue,
                    _ => (),
                }
            }
            ctrl["deviceInfo"].as_array_mut().unwrap().push(template);
        }
        batch(
            &Inputs {
                menu: &menu,
                controls: &ctrl,
                info: &info,
                links,
                route: &out,
            },
            enable,
            |p| {
                let mut b = edid::fixture(
                    p,
                    if p % 2 == 1 { 128 } else { 256 },
                    if p == 3 {
                        profile::EARLY
                    } else {
                        "2c0f7f07150750570600670400"
                    },
                );
                if variant.starts_with("builtin") && p != sink && p != 3 {
                    b = edid::fixture(p, 256, "2c095707150750570701670407");
                    let t = &mut b[256..384];
                    t.copy_within(14..127, 10);
                    t[123..127].fill(0);
                    t[2] -= 4;
                    t[127] = t[..127].iter().fold(0u8, |s, v| s.wrapping_sub(*v));
                }
                if variant == "hd" || variant == "builtin_hd" {
                    b = edid::build(p, &b, Offer::Hd)?.1;
                }
                if variant == "corrupt" && p == 4 {
                    b[80] ^= 1;
                }
                Ok(b)
            },
        )
    }
    #[test]
    fn two_standby_templates_and_two_dynamic_on_live_earc() {
        for enable in [true, false] {
            for stage in ["builtin", "builtin_hd", "builtin_cache"] {
                let v = run(2, enable, stage).unwrap();
                assert_eq!(
                    v.iter().map(|a| (a.port, a.builtin)).collect::<Vec<_>>(),
                    vec![(1, true), (3, false), (4, true), (2, false)]
                );
                for a in &v {
                    assert_eq!(a.edit.unchanged(), enable == (stage == "builtin_hd"));
                    if a.builtin {
                        assert_eq!(
                            a.edit.target,
                            if enable {
                                "320957071507505707013d1ec05f7e07670407"
                            } else {
                                "2c095707150750570701670407"
                            }
                        );
                    }
                }
            }
        }
    }
    #[test]
    fn manual_switch_even_when_all_correct_and_only_two_live_rows() {
        for sink in 1..=4 {
            for enable in [true, false] {
                for variant in ["stock", "hd", "pcm"] {
                    let v = run(sink, enable, variant).unwrap();
                    assert_eq!(v.len(), 4);
                    assert_eq!(v[3].port, sink);
                    let mut after = std::array::from_fn(|_| String::new());
                    for a in &v {
                        assert_eq!(after[a.port - 1], "");
                        assert_eq!(
                            a.edit.unchanged(),
                            (variant == "hd") == (enable && (variant != "pcm" || a.port == sink))
                        );
                        after[a.port - 1] = a.edit.after.clone();
                    }
                    verify(&v, &after).unwrap();
                    assert!(verify(&v[..3], &after).is_err());
                    after[0].push('0');
                    assert!(verify(&v, &after).is_err());
                }
            }
        }
    }
    #[test]
    fn unstable_sibling_gets_a_read_only_retry_without_repeating_the_batch() {
        let a = run(2, false, "builtin_hd").unwrap().pop().unwrap();
        let plan = |enable| {
            Ok(Plan {
                generation: String::new(),
                changes: run(2, enable, "builtin_hd").unwrap(),
            })
        };
        assert_eq!(next_input(&a, plan(false), || panic!()).unwrap(), a);
        assert_eq!(
            next_input(&a, Err("HDMI refresh changed"), || plan(false)).unwrap(),
            a
        );
        assert!(next_input(&a, Err("menu changed"), || plan(true)).is_err());
        assert!(next_input(&a, Err("links changed"), || Err("still changing")).is_err());
    }
    #[test]
    fn refuse_full_refresh_on_unconfirmed_control_or_edid() {
        for bad in [
            "wrong",
            "missing",
            "duplicate",
            "different",
            "duplicate_live",
            "corrupt",
        ] {
            for enable in [true, false] {
                assert!(run(2, enable, bad).is_err(), "{bad}");
            }
        }
    }
}
