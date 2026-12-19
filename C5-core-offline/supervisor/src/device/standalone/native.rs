//! Bounded LG-profile experiment. No EIM publication, source control or
//! workstation liveness signal. The lab owns only the setup and rollback.
use super::super::live::Engine;
use super::*;

fn eligible(v: &View) -> bool {
    v.model == profile::TRIAL
        && v.output.route == Route::Earc
        && v.output.confirmed
        && v.output.hd
        && v.output.receiver.measured_pair
        && v.output.sink.is_some()
}

fn offered(p: &Port) -> bool {
    p.present
        && p.advertised == edid::Advertised::CoreAndHd
        && p.role == "already_published"
        && p.edit
            .as_ref()
            .is_some_and(|e| e.unchanged() && p.digest == e.before)
}

fn ready(v: &View) -> bool {
    eligible(v)
        && v.ports.iter().all(|p| match p.role {
            "return_channel" | "disconnected" | "pcm_or_unknown" => true,
            "awaiting_selection" => v.front != p.number.to_string(),
            _ => offered(p),
        })
        && v.ports.iter().any(offered)
}

fn active(v: &View) -> Option<&Port> {
    let n = v.front.parse::<usize>().ok()?;
    v.ports
        .iter()
        .find(|p| p.number == n && Some(n) != v.output.sink && offered(p))
}

// Reuse the observer's physical socket, receiver, actual offer and input
// policy. Other inputs may legitimately still be waiting for LG.
pub(in crate::device) fn recovery_route(port: usize, base: &Snapshot, id: u64) -> Result<()> {
    let digest = base
        .ports
        .get(port.checked_sub(1).ok_or("socket")?)
        .ok_or("socket")?;
    let v = observe_for(Some(base))?;
    check(
        v.driver == id
            && v.transport
            && eligible(&v)
            && active(&v).is_some_and(|p| p.number == port && &p.digest == digest),
        "no matching active eARC offer",
    )
}
// Reuse the actual selected socket, receiver and offer checks for startup.
// A quiet HDMI input need not have a running transport clock.
pub(in crate::device) fn startup_ready() -> Result<String> {
    let v = observe()?;
    check(
        v.driver == 0
            && eligible(&v)
            && (active(&v).is_some()
                || v.front == "home"
                || v.ports.iter().any(|p| {
                    v.front == p.number.to_string() && Some(p.number) != v.output.sink && !p.present
                })),
        "startup HDMI profile pending",
    )?;
    Ok(sha(serde_json::to_string(&v)
        .map_err(|_| "startup view")?
        .as_bytes()))
}
fn summary(v: &View) -> Value {
    json!({"front":v.front,"output":v.output,"model":v.model,"ports":v.ports.iter().map(|p|
        json!([p.number,p.role,&p.digest[..12],p.edit.as_ref().map(|e| &e.original)])).collect::<Vec<_>>()})
}

// Only the physical lab preparation assumes this measured set of inputs.
// Once ready, the worker classifies the current sockets on every pass.
pub(in crate::device) fn prepare(base: &Snapshot, guard: &mut guard::Guard) -> Result<()> {
    base.stock()?;
    check(
        base.enhanced && Snapshot::read()? == *base,
        "native trial preimage",
    )?;
    profile::to_model(true)?;
    guard.send("tick")?;
    let mut v = observe()?;
    report(&json!({"model_transition":summary(&v)}))?;
    check(
        eligible(&v) && v.driver == 0 && v.front == "1",
        "eARC unavailable",
    )?;
    if !ready(&v) && v.ports[0].digest == STOCK1 {
        sleep(850);
        v = observe()?;
        if !ready(&v) && v.ports[0].digest == STOCK1 {
            profile::regenerate(base, true)?;
            guard.send("tick")?;
            v = observe()?;
            report(&json!({"lg_refresh":summary(&v)}))?;
        }
    }
    let mut stable = Tracker::default();
    for _ in 0..8 {
        check(
            v.driver == 0 && v.front == "1",
            "input changed during preparation",
        )?;
        if stable.see(now(), v.clone()) && ready(&v) && active(&v).is_some() {
            check(
                services()? == base.services
                    && cache()? == base.cache
                    && database()? == [DB, profile::CHANGED]
                    && absent()?,
                "LG generation changed",
            )?;
            stable_pcm(true, 0)?;
            return report(&json!({"native_profiles":summary(&v),"published":0}));
        }
        sleep(410);
        v = observe()?;
        guard.send("tick")?;
    }
    report(&json!({"unsettled":summary(&v)}))?;
    Err("native profiles incomplete")
}

pub(in crate::device) fn rehearsal() -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    stable_pcm(true, 0)?;
    let mut g = guard::armed_guard("--c5-native-guard")?;
    // Only the rehearsal selects the secondary input. The resident loop
    // waits for a real selection, and never credits a proposed capability.
    let res = prepare(&base, &mut g).and_then(|_| {
        g.send("tick")?;
        profile::launch(3)?;
        sleep(3650);
        let v = observe()?;
        report(&json!({"selected":summary(&v)}))?;
        check(
            v.front == "3" && active(&v).is_some() && eligible(&v),
            "no native secondary profile",
        )?;
        profile::home()?;
        sleep(2400);
        stable_pcm(true, 0)?;
        Ok(())
    });
    let back = g.finish("restored");
    let end = Snapshot::read()?;
    report(&json!({"stock":end==base,"final":end,"guard":back.is_ok(),"test_error":res.err()}))?;
    back?;
    check(end == base, "native preparation rollback")?;
    res
}

fn decoder(f: &Frame, p: usize) -> Option<usize> {
    let key = format!("HDMI_PORT{}", driver_index(p).ok()?);
    let mut live = f.decoders.iter().enumerate().filter(|(_, d)| d[1] == "1");
    let (slot, row) = live.next()?;
    (live.next().is_none() && slot <= 1 && row[0] == key && row[5] == "1" && row[2] == "0")
        .then_some(slot)
}

fn match_input(v: &View, f: &Frame) -> Option<(usize, usize)> {
    let p = active(v)?;
    let slot = decoder(f, p.number)?;
    (eligible(v)
        && v.transport
        && v.driver == f.owner
        && f.owner != 0
        && p.digest == f.edid
        && f.clocked()
        && f.output(true)
        && f.outputs.2[3] == "Pass-Through"
        && matches!(
            (f.hdmi[2].as_str(), f.hdmi[3].as_str()),
            ("DTS", "48000") | ("DTS_HD" | "DTS_HD_HRA", "192000")
        ))
    .then_some((p.number, slot))
}

// Start a transition with the very same clock sample used for the
// comparison. A second clock read could place the start in the future.
fn within(start: &mut Option<u64>, at: u64, budget: u64) -> bool {
    at.checked_sub(*start.get_or_insert(at))
        .is_some_and(|age| age < budget)
}

// An input switch can roll the kernel ring past the preceding callback.
// Inspect it in overlapping windows while the acceptance count is quiet.
// Never advance past an unverified acceptance or a gap in log coverage.
fn checkpoint(
    cursor: &mut u64,
    before_stats: u64,
    read: impl FnOnce(u64) -> Result<Vec<String>>,
) -> Result<bool> {
    if before_stats.saturating_sub(*cursor) < 1_500_000 {
        return Ok(false);
    }
    let through = before_stats - 350_000;
    for line in read(*cursor)? {
        if line.contains("hd status codec=") && line.ends_with(": accepted") {
            let at = crate::output::stamp(&line).ok_or("undated acceptance")?;
            check(at <= *cursor || at > through, "untracked acceptance")?;
        }
    }
    *cursor = through;
    Ok(true)
}

// This deadline bounds a supervised experiment only. Source selection is
// passive. The separate 26 ms sampler and both watchdogs remain on the C5.
pub(in crate::device) fn listen(e: &mut Engine<'_>) -> Result<()> {
    let mut track = Tracker::<View>::default();
    let mut newest = e.start;
    let mut seen = 0;
    let mut provisional = None;
    let mut last = None;
    let mut request_count = 0;
    let mut log_checks = 0;
    let mut pending_read = None;
    report(&json!({"standalone":true,"owner":e.id,"stdin":false,"seconds":64}))?;
    while now() - e.start < 64_000_000 {
        let v = match observe() {
            Ok(v) => v,
            Err(err) => {
                track.invalidate();
                if pending_read.is_none() {
                    report(&json!({"transient":err,"at":now()}))?;
                }
                check(within(&mut pending_read, now(), 2_500_000), err)?;
                sleep(80);
                continue;
            }
        };
        pending_read = None;
        check(
            v.driver == e.id && eligible(&v),
            "route or driver no longer owned",
        )?;
        let stable = track.see(now(), v.clone());
        let before_stats = now();
        let count = e.stats()?["hd_status_accepts"];
        check(
            count == seen || count == seen + 1,
            "unexpected DTS status count",
        )?;
        let key = (track.epoch, stable);
        if last != Some(key) {
            report(
                &json!({"observed":summary(&v),"stable":stable,"epoch":track.epoch,"at":now()}),
            )?;
            last = Some(key);
        }
        if count > seen {
            check(
                within(&mut provisional, now(), 1_500_000),
                "unverified eARC callback",
            )?;
            if let Some(p) = active(&v) {
                let f = Frame::read(p.number)?;
                if let Some((port, slot)) = match_input(&v, &f) {
                    let lines = driver::log(newest)?;
                    if let Ok(cb) =
                        crate::output::verify(&lines, newest, now(), &f.hdmi[2], slot, true)
                    {
                        check(
                            foreground()? == v.front
                                && owner()? == e.id
                                && counters()?["hd_status_accepts"] == count,
                            "source changed at confirmation",
                        )?;
                        report(
                            &json!({"format":f.hdmi[2],"hz":f.hdmi[3],"callback":cb,"port":port,
                            "count":count,"owner":e.id,"slot":slot,"at":now(),"edid":f.edid}),
                        )?;
                        seen = count;
                        newest = cb;
                        provisional = None;
                    }
                }
            }
        } else if checkpoint(&mut newest, before_stats, driver::log)? {
            log_checks += 1;
        }
        if provisional.is_none() && stable && ready(&v) {
            e.beat()?;
        }
        request_count += 1;
        sleep(100);
    }
    check(
        provisional.is_none() && counters()?["hd_status_accepts"] == seen,
        "late audio status",
    )?;
    e.event("close", json!({}))?;
    report(
        &json!({"local_expiry":true,"callbacks":seen,"observations":request_count,
        "log_checks":log_checks,"owner":e.id}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn quiet_input_changes_can_outlast_the_log() {
        let mut cursor = 1_000_000;
        for at in (1_000_000..65_000_000).step_by(440_000) {
            checkpoint(&mut cursor, at, |start| {
                check(at - start <= 2_000_000, "ring overrun")?;
                Ok(vec![])
            })
            .unwrap();
            assert!(cursor < at || cursor == 1_000_000);
        }
        assert!(cursor > 63_000_000);
        let old = cursor;
        assert!(checkpoint(&mut cursor, old + 2_000_000, |_| Err("gap")).is_err());
        assert_eq!(cursor, old);
    }
    #[test]
    fn checkpoint_keeps_a_racing_acceptance_in_scope() {
        let mut cursor = 1_000_000;
        let log = |_| {
            Ok(vec![
                "[    2.400000] hd status codec=5: accepted".to_string()
            ])
        };
        assert!(checkpoint(&mut cursor, 2_500_000, log).unwrap());
        assert_eq!(cursor, 2_150_000);
        assert!(checkpoint(&mut cursor, 4_000_000, log).is_err());
        assert_eq!(cursor, 2_150_000);
    }
    #[test]
    fn transition_time_is_measured_from_one_sample() {
        let mut t = None;
        assert!(within(&mut t, 80, 100));
        assert_eq!(t, Some(80));
        assert!(within(&mut t, 179, 100));
        assert!(!within(&mut t, 180, 100));
        assert!(!within(&mut t, 79, 100));
        t = None;
        assert!(within(&mut t, u64::MAX, 100));
    }
    fn sample(n: usize) -> (View, Frame) {
        let id = "0".repeat(64);
        let block = "320f7f071507505706003d1ec05f7e07675400".to_string();
        let port = Port {
            number: n,
            present: true,
            role: "already_published",
            digest: id.clone(),
            advertised: edid::Advertised::CoreAndHd,
            edit: Some(Edit {
                original: block.clone(),
                target: block,
                before: id.clone(),
                after: id.clone(),
                speaker: String::new(),
            }),
        };
        let v = View {
            front: n.to_string(),
            ports: vec![port],
            model: profile::TRIAL.into(),
            driver: 8,
            transport: true,
            output: Output {
                route: Route::Earc,
                receiver: Receiver {
                    measured_pair: true,
                    ..Receiver::default()
                },
                sink: Some(n % 4 + 1),
                core: true,
                hd: true,
                confirmed: true,
            },
            generation: "a".into(),
        };
        let mut d = ["", "1", "0", "DTS_HD", "8", "1"].map(str::to_owned);
        d[0] = format!("HDMI_PORT{}", 4 - n);
        let f = Frame {
            begin: 0,
            end: 20,
            owner: 8,
            decoders: vec![d],
            arc_on: "0".into(),
            arc_fields: Value::Null,
            optic_fields: Value::Null,
            hdmi: ["1", "1", "DTS_HD", "192000", "1", "1"].map(str::to_owned),
            outputs: (
                10,
                ["0", "0", "0", "1", "", "", "", ""].map(str::to_owned),
                ["1", "1", "0", "Pass-Through", "", ""].map(str::to_owned),
                ["On", "", ""].map(str::to_owned),
            ),
            edid: id,
            input1: String::new(),
        };
        (v, f)
    }
    #[test]
    fn late_source_on_any_input_requires_matching_decoder_and_generation() {
        for p in 1..=4 {
            let (mut v, mut f) = sample(p);
            let mut t = Tracker::default();
            v.ports[0].present = false;
            assert!(!t.see(1, v.clone()));
            assert!(t.see(650001, v.clone()));
            assert!(match_input(&v, &f).is_none());
            v.ports[0].present = true;
            assert!(!t.see(750001, v.clone()));
            assert!(t.see(1450001, v.clone()));
            assert!(ready(&v));
            assert_eq!(match_input(&v, &f), Some((p, 0)));
            f.hdmi[2] = "DTS".into();
            assert!(match_input(&v, &f).is_none());
            f.hdmi[3] = "48000".into();
            f.decoders[0][3] = "DTS".into();
            assert_eq!(match_input(&v, &f), Some((p, 0)));
            f.decoders[0][0] = "HDMI_PORT9".into();
            assert!(match_input(&v, &f).is_none());
            let (_, f) = sample(p);
            v.output.sink = Some(p);
            assert!(match_input(&v, &f).is_none());
        }
    }
    #[test]
    fn only_an_inactive_source_may_wait_for_lg() {
        let (mut v, _) = sample(1);
        let (w, _) = sample(4);
        let mut p = w.ports[0].clone();
        p.role = "awaiting_selection";
        v.ports.push(p);
        assert!(ready(&v));
        v.front = "4".into();
        assert!(!ready(&v) && active(&v).is_none());
    }
    #[test]
    fn no_hd_credit_for_missing_or_conflicting_evidence() {
        let (v, f) = sample(4);
        for route in [Route::Optical, Route::Arc, Route::Suspend] {
            let mut w = v.clone();
            w.output.route = route;
            assert!(!ready(&w));
            assert!(match_input(&w, &f).is_none());
        }
        for i in 0..10 {
            let (mut v, mut f) = sample(4);
            match i {
                0 => v.output.hd = false,
                1 => v.driver = 4,
                2 => v.transport = false,
                3 => v.ports[0].edit = None,
                4 => f.outputs.2[2] = "1".into(),
                5 => f.edid.clear(),
                6 => f.decoders.push(f.decoders[0].clone()),
                7 => v.output.receiver.measured_pair = false,
                8 => v.ports[0].advertised = edid::Advertised::LimitedHd,
                _ => v.model = "TrueHD".into(),
            }
            assert!(match_input(&v, &f).is_none());
        }
    }
}
