//! Only the two measured dynamic HDMI inputs can be republished. Model and
//! service recovery are performed after the independent driver shutdown.
use super::*;
pub(super) const TRIAL: &str = "TrueHD+dts";
pub(super) const CHANGED: &str = "2ec8d82203969e2fd5ff5818d587759924b22ca266cbf620978aae4dce38f701";
pub(super) const NEW3: &str = "c150d2a9f3783fa9788ba8337c8c2b65b1b5b4c8c6d5c0bb288709cbbbddfb20";
pub(super) const NEW1: &str = "dbae8a2490cc580b8c73a89ebee8664ee812e8b108e2dfe766699f328f4c60ae";
const DTS: &str = "320f7f071507505706003d1ec05f7e07675400";
pub(super) const EARLY: &str = "2c0f7f07150750570600675400";
const LIMITED: &str = "290957071507503d04c0";
const DIRECT: &str = "26095707150750";
const WIDE: &str = "2c0957071507503d1ec05f7e07";
const NEW2: &str = "51ef42c97d22131562db44fb9dcb623c2edeb9749f3221033bc794056a9757e5";
pub(super) const REDUCED3: &str =
    "08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415";
const SECOND: &str = "320f7f071507505706003d1ec05f7e07670400";

pub(super) fn launch(port: u8) -> Result<()> {
    check(matches!(port, 1 | 3), "input selection")?;
    luna("input", json!({"id":format!("com.webos.app.hdmi{port}")}))?;
    let deadline = now() + 5_500_000;
    loop {
        if foreground()? == port.to_string() {
            return Ok(());
        }
        check(now() < deadline, "input not selected")?;
        sleep(170)
    }
}
pub(super) fn home() -> Result<()> {
    match foreground()?.as_str() {
        "3" => launch(1),
        "1" => Ok(()),
        _ => Err("input changed by user"),
    }
}
pub(super) fn toggle(on: bool) -> Result<()> {
    let v = if on { "on" } else { "off" };
    let m = menu()?;
    check(
        m[0] == "external_arc" && m[1] == "passThrough" && m[3..] == ["bitstream", "bitstream"],
        "unowned sound settings",
    )?;
    if m[2] != v {
        check(
            m[2] == if on { "off" } else { "on" },
            "unrecognized setting",
        )?;
        luna(
            "setting",
            json!({"category":"sound","settings":{"eArcSupport":v}}),
        )?;
    }
    check(menu()?[2] == v, "eARC setting readback")
}
pub(super) fn to_model(on: bool) -> Result<()> {
    let (old, new, before, after) = if on {
        ("TrueHD", TRIAL, FACTORY, CHANGED)
    } else {
        (TRIAL, "TrueHD", CHANGED, FACTORY)
    };
    let initial = model()?;
    let db = database()?;
    if !on && initial == new && db == [DB, after] {
        return Ok(());
    }
    check(
        initial == old && db == [DB, before] && absent()?,
        "unowned model",
    )?;
    luna("model_set", json!({"configs":{"tv.model.edidType":new}}))?;
    sleep(850);
    check(
        model()? == new && database()? == [DB, after],
        "model readback",
    )
}
fn pair(
    enhanced: bool,
    port: usize,
    revert: bool,
    prior: &str,
) -> Result<(&'static str, &'static str)> {
    check(matches!(port, 1 | 3), "unowned input")?;
    let n = (port - 1) / 2;
    if enhanced {
        let new = [NEW1, NEW3][n];
        let old = [STOCK1, STOCK3][n];
        check(
            prior == if revert { new } else { old } || optical_profile::limited(port, prior),
            "unexpected eARC preimage",
        )?;
        Ok(if revert { (EARLY, old) } else { (DTS, new) })
    } else {
        if revert {
            check(prior == crate::arc::CORE[n], "unexpected ARC preimage")?;
            Ok((DIRECT, crate::arc::STOCK[n]))
        } else {
            check(
                prior == crate::arc::STOCK[n] || prior == crate::arc::WIDE[port - 1],
                "unexpected ARC preimage",
            )?;
            Ok((LIMITED, crate::arc::CORE[n]))
        }
    }
}
pub(super) fn dynamic(c: &Value, enhanced: bool, port: usize) -> Result<()> {
    for (group, field, speaker) in [("data", "sads", "sadb"), ("deviceInfo", "SADs", "SADB")] {
        let mut rows = c[group]
            .as_array()
            .ok_or("control list")?
            .iter()
            .filter(|r| {
                r["inputPort"] == port && (group == "data" || r["outputType"] == "external_arc")
            });
        let r = rows.next().ok_or("missing HDMI record")?;
        let a = r[field].as_str().ok_or("bad SAD")?;
        check(
            rows.next().is_none()
                && r["inputType"] == "hdmi"
                && (if group == "data" {
                    r["ctrlType"] == 2
                } else {
                    r["dynamicEdid"] == true
                })
                && (if enhanced {
                    matches!(a, EARLY | DTS) && r[speaker] == "835f0000"
                } else {
                    matches!(a, DIRECT | WIDE) && r[speaker] == ""
                }),
            "unexpected HDMI record",
        )?;
    }
    Ok(())
}
pub(super) fn publish(
    base: &Snapshot,
    p: usize,
    prior: &str,
    revert: bool,
    id: u64,
) -> Result<u64> {
    let (block, target) = pair(base.enhanced, p, revert, prior)?;
    check(receiver()?.0 == base.enhanced, "publication receiver")?;
    check(services()? == base.services, "publication services")?;
    check(cache()? == base.cache, "publication cache")?;
    check(menu()? == ORDINARY, "publication menu")?;
    let sink = base.receiver["port"].as_u64().ok_or("receiver port")? as usize;
    check(link_pair(p, sink)? == [1, 1], "publication cables")?;
    dynamic(&controls()?, base.enhanced, p)?;
    if optical_profile::limited(p, prior) {
        // A dynamic row can already show LG's stock audio block while the
        // actual input EDID still contains our Optical block.
        let f = Frame::read(p)?;
        check(
            base.enhanced
                && (revert || id > 0)
                && f.owner == id
                && f.output(true)
                && f.edid == prior
                && receiver()?.1 == base.receiver,
            "optical release context",
        )?;
    }
    check(
        if revert {
            absent()? && model()? == "TrueHD" && database()? == base.db
        } else {
            model()? == TRIAL
                && database()? == [DB, CHANGED]
                && owner()? == id
                && (id > 0 || base.enhanced && absent()?)
        },
        "publication owner",
    )?;
    check(edid(p)? == prior, "input profile changed")?;
    let data = json!({"earc_audio":block,"hpd_reset":true}).to_string();
    luna("publish", json!({"id":format!("HDMI_{p}"),"values":data}))?;
    let deadline = now() + 2_600_000;
    while edid(p)? != target {
        check(now() < deadline, "publication not confirmed")?;
        sleep(100)
    }
    let confirmed_at = now();
    if !base.enhanced && !revert {
        // Any source can pulse its 5 V line while acquiring the EDID.
        // Confirm stable presence before checking the next publication.
        let start = now();
        let mut up = None;
        let mut pulse = false;
        loop {
            let levels = link_pair(p, sink)?;
            check(
                levels[1] == 1 && now() - start < 2_700_000,
                "ARC source did not settle",
            )?;
            if levels[0] == 1 {
                let t = now();
                if t - *up.get_or_insert(t) >= 620_000 {
                    break;
                }
            } else {
                up = None;
                pulse = true;
            }
            sleep(60)
        }
        check(
            edid(p)? == target && owner()? == id,
            "changed during HDMI pulse",
        )?;
        report(&json!({"arc_publication":p,"source_pulse":pulse,"settled_us":now()-start}))?;
    }
    Ok(confirmed_at)
}
pub(super) fn activate(base: &Snapshot) -> Result<()> {
    base.stock()?;
    check(Snapshot::read()? == *base, "baseline changed")?;
    to_model(true)?;
    if base.enhanced {
        publish(base, 3, STOCK3, false, 0)?;
        sleep(2100);
        let s = Snapshot::read()?;
        check(
            s.ports[0] == STOCK1
                && s.ports[2] == NEW3
                && s.ports[1] == base.ports[1]
                && s.ports[3] == crate::arc::WIDE[3]
                && s.services == base.services
                && s.cache == base.cache
                && s.front == "1"
                && s.menu == ORDINARY
                && s.receiver == base.receiver
                && s.model == TRIAL
                && s.db == [DB, CHANGED],
            "eARC announcement",
        )?;
    }
    stable_pcm(base.enhanced, 0)?;
    Ok(())
}
fn await_receiver(enhanced: bool) -> Result<Value> {
    for _ in 0..25 {
        if let Ok((x, r)) = receiver() {
            if x == enhanced && Frame::read(1)?.output(x) {
                return Ok(r);
            }
        }
        sleep(450)
    }
    Err("receiver did not return")
}
// An inactive HDMI 3 can keep the previous sink's advertisement after a
// physical ARC/eARC cable change. A stock selection lets LG refresh it.
pub(super) fn sync_stock() -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    if base.stock().is_ok() {
        stable_pcm(base.enhanced, 0)?;
        return report(&json!({"refreshed":false}));
    }
    let (prior, previous, expected) = if base.enhanced {
        (crate::arc::STOCK[1], DIRECT, EARLY)
    } else {
        (STOCK3, EARLY, DIRECT)
    };
    let next = baseline_links(base.enhanced)[2];
    check(
        base.ports[2] == prior || base.ports[2] == next,
        "unrelated HDMI 3",
    )?;
    let mut projected = base.clone();
    projected.ports[2] = next.to_owned();
    let rows = projected.controls["data"]
        .as_array_mut()
        .ok_or("HDMI control list")?;
    let mut source = rows.iter_mut().filter(|v| v["inputPort"] == 3);
    let row = source.next().ok_or("HDMI 3 control")?;
    check(
        source.next().is_none()
            && row["ctrlType"] == 2
            && row["inputType"] == "hdmi"
            && (row["sads"] == previous || row["sads"] == expected),
        "unowned input control",
    )?;
    row["sads"] = json!(expected);
    projected.stock()?;
    stable_pcm(base.enhanced, 0)?;
    let g = guard::armed_guard("--c5-input-guard")?;
    let result = cycle(&base);
    g.finish("restored")?;
    result?;
    let mut end = Snapshot::read()?;
    end.stock()?;
    end.controls = base.controls.clone();
    end.ports = base.ports.clone();
    check(end == base, "other stock state changed")?;
    stable_pcm(base.enhanced, 0)?;
    report(&json!({"refreshed":true,"enhanced":base.enhanced}))
}
fn cycle(base: &Snapshot) -> Result<()> {
    check(
        absent()?
            && model()? == "TrueHD"
            && database()? == base.db
            && foreground()? == "1"
            && services()? == base.services
            && menu()? == ORDINARY
            && receiver()?.0 == base.enhanced
            && pins()? == [1, 1],
        "stock input check",
    )?;
    let changed = launch(3);
    sleep(4600);
    home()?;
    changed?;
    sleep(2100);
    Ok(())
}
// LG can reacquire eARC on the selected input while the inactive input
// retains the reduced profile. Never publish over a disabled control row.
fn reduced_row(c: &Value) -> bool {
    c["data"].as_array().is_some_and(|rows| {
        let mut port = rows.iter().filter(|v| v["inputPort"] == 3);
        port.next().is_some_and(|v| {
            v["inputType"] == "hdmi" && v["ctrlType"] == 1 && v["sads"] == "" && v["sadb"] == ""
        }) && port.next().is_none()
    })
}
fn reset_templates(base: &Snapshot) -> Result<Value> {
    check(
        absent()?
            && model()? == "TrueHD"
            && database()? == base.db
            && foreground()? == "1"
            && services()? == base.services
            && cache()? == base.cache
            && menu()? == ORDINARY
            && pins()? == [1, 1]
            && receiver()?.1["templates"] == json!([DTS, SECOND, DTS, SECOND]),
        "template owner",
    )?;
    refresh_earc()
}

fn refresh_earc() -> Result<Value> {
    let g = guard::armed_guard("--c5-setting-guard")?;
    let off = toggle(false);
    sleep(4600);
    g.finish("restored")?;
    off?;
    await_receiver(true)?;
    sleep(1200);
    await_receiver(true)
}
fn restore_model(base: &Snapshot) -> Result<()> {
    // The module must have been removed before doing any publication. The
    // preimage check is never relaxed, even on a watchdog timeout.
    let limit = now() + 18_000_000;
    while !absent()? {
        check(now() < limit, "driver did not release")?;
        sleep(200)
    }
    let mut ok = false;
    for _ in 0..3 {
        if to_model(false).is_ok() {
            ok = true;
            break;
        }
        sleep(650);
    }
    check(ok, "model did not restore")?;
    home()?;
    check(database()? == base.db, "model database changed")
}

// The lab starts with stock LG settings. An already correct profile must
// never cause a reconnect. For the initial transition or rollback only,
// let LG refresh stale templates once under a second settings watchdog.
pub(super) fn regenerate(base: &Snapshot, enabling: bool) -> Result<()> {
    let (expected, db, old) = if enabling {
        (TRIAL, CHANGED, STOCK1)
    } else {
        ("TrueHD", FACTORY, NEW1)
    };
    let s = Snapshot::read()?;
    check(
        base.enhanced
            && s.enhanced
            && s.absent
            && s.owner == 0
            && s.model == expected
            && s.db == [DB, db]
            && s.ports[0] == old
            && s.front == "1"
            && s.pins == base.pins
            && s.menu == base.menu
            && s.display == base.display
            && s.services == base.services
            && s.cache == base.cache
            && s.receiver["caps"] == base.receiver["caps"]
            && s.receiver["port"] == base.receiver["port"],
        "unowned eARC refresh",
    )?;
    let templates = &s.receiver["templates"];
    check(
        if enabling {
            templates == &base.receiver["templates"] && s.ports[1] == base.ports[1]
        } else {
            s.ports[1] == NEW2
                && (templates == &json!([DTS, SECOND, DTS, SECOND])
                    || templates == &json!([DTS, SECOND, SECOND, SECOND]))
        },
        "unrecognized LG templates",
    )?;
    refresh_earc()?;
    stable_pcm(true, 0)?;
    Ok(())
}

pub(super) fn native_restore(base: &Snapshot) -> Result<()> {
    restore_model(base)?;
    await_receiver(true)?;
    if edid(1)? == NEW1 {
        regenerate(base, false)?;
    }
    let s = Snapshot::read()?;
    if matches!(s.ports[2].as_str(), REDUCED3 | NEW3)
        && s.ports[0..2] == base.ports[0..2]
        && s.ports[3] == STOCK4
    {
        cycle(base)?;
    }
    check(Snapshot::read()? == *base, "LG profile restoration")?;
    stable_pcm(true, 0)?;
    Ok(())
}

pub(super) fn finish(base: &Snapshot) -> Result<()> {
    restore_model(base)?;
    let mut rec = await_receiver(base.enhanced)?;
    if base.enhanced {
        if edid(3)? == REDUCED3 {
            let p = ports()?;
            check(
                reduced_row(&controls()?) && display()? == base.display && p[3] == STOCK4,
                "unexpected reduced input",
            )?;
            if rec["templates"][0] == DTS {
                check(p[0] == NEW1 && p[1] == NEW2, "different eARC proposal")?;
                rec = reset_templates(base)?;
            }
            let p = ports()?;
            check(
                rec == base.receiver && p[0..2] == base.ports[0..2] && p[3] == STOCK4,
                "unconfirmed stock templates",
            )?;
            if p[2] == REDUCED3 {
                check(reduced_row(&controls()?), "HDMI 3 already changed")?;
                cycle(base)?;
            }
        }
        for (p, held) in [(3, NEW3), (1, NEW1)] {
            let cur = edid(p)?;
            if cur == held || optical_profile::limited(p, &cur) {
                publish(base, p, &cur, true, 0)?;
                sleep(2100)
            } else {
                check(cur == base.ports[p - 1], "changed input before rollback")?;
            }
        }
        rec = await_receiver(true)?;
        if rec["templates"][0] == DTS {
            rec = reset_templates(base)?;
        }
    } else {
        if ports()? != base.ports || await_receiver(false)? != base.receiver {
            cycle(base)?
        }
        for (p, held) in [(3, crate::arc::CORE[1]), (1, crate::arc::CORE[0])] {
            if edid(p)? == held {
                publish(base, p, held, true, 0)?;
                sleep(2650)
            }
        }
        rec = await_receiver(false)?;
    }
    check(rec == base.receiver, "different receiver templates")?;
    let mut current = Snapshot::read()?;
    if current.controls != base.controls && current.ports == base.ports {
        let records = current.controls["data"].as_array().ok_or("control cache")?;
        let stale = records.iter().any(|v| {
            v["inputPort"] == 3
                && v["ctrlType"] == 2
                && v["sads"] == if base.enhanced { DTS } else { WIDE }
        });
        let mut copy = current.clone();
        copy.controls = base.controls.clone();
        check(stale && copy == *base, "unrelated control changes")?;
        cycle(base)?;
        current = Snapshot::read()?;
    }
    check(current == *base, "final TV records differ")?;
    stable_pcm(base.enhanced, 0)?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn restore_exact_optical_profiles_on_their_own_inputs() {
        for (n, p) in [1, 3].into_iter().enumerate() {
            let held = optical_profile::TARGET[n];
            assert_eq!(
                pair(true, p, true, held).unwrap(),
                (EARLY, [STOCK1, STOCK3][n])
            );
            assert_eq!(pair(true, p, false, held).unwrap(), (DTS, [NEW1, NEW3][n]));
            assert!(pair(true, 4 - p, true, held).is_err());
            assert!(pair(false, p, true, held).is_err());
            assert!(pair(true, p, true, "unrecognized").is_err());
        }
    }
    #[test]
    fn disabled_hdmi3_only() {
        let row = json!({"inputType":"hdmi","ctrlType":1,"inputPort":3,"sads":"","sadb":""});
        assert!(reduced_row(&json!({"data":[row]})));
        assert!(!reduced_row(&json!({"data":[row,row]})));
        for (k, v) in [
            ("inputPort", json!(1)),
            ("ctrlType", json!(2)),
            ("sads", json!(DTS)),
            ("sadb", json!("835f0000")),
        ] {
            let mut x = row.clone();
            x[k] = v;
            assert!(!reduced_row(&json!({"data":[x]})));
        }
    }
    #[test]
    fn no_hd_on_direct() {
        for p in [1, 3] {
            let k = (p - 1) / 2;
            for old in [crate::arc::STOCK[k], crate::arc::WIDE[p - 1]] {
                assert_eq!(
                    pair(false, p, false, old).unwrap(),
                    (LIMITED, crate::arc::CORE[k])
                );
            }
            assert_eq!(pair(false, p, true, crate::arc::CORE[k]).unwrap().0, DIRECT);
            assert!(pair(true, p, false, crate::arc::STOCK[k]).is_err());
        }
    }
    #[test]
    fn no_unowned_port() {
        for p in [0, 2, 4, 99] {
            assert!(pair(true, p, false, STOCK3).is_err());
        }
        assert!(pair(true, 3, false, NEW3).is_err());
        assert!(pair(true, 1, true, STOCK1).is_err());
    }
}
