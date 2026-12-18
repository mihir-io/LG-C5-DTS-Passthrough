//! Select the C5's per-input audio data while the optical transmitter owns
//! the output. The EIM selector named is_earc chooses the programmable
//! table. It does not select the sound output or change the receiver.
use super::*;
use optical::{isolated, OPTICAL};

const CORE: &str = "2f0957071507505707013d04c0670407";
const STOCK: [&str; 2] = [
    "cf2ff67b5405d318ea663816c3659125c68d091971db81113eef005481064c0b",
    "08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415",
];
pub(super) const BROAD: [&str; 2] = [
    "211783b42ab2baeeaab1bb4d89cc266a08ee0ccb96b95c08ac3238eb2c74fa66",
    "0012be7a31ff7b1c5043535c287808c14414e1495b950f03fef47bcd934fea3e",
];
pub(super) const TARGET: [&str; 2] = [
    "7861c349355a8777e210b2f6f14d29762b46057a57e9c63862d9a870103df490",
    "04a24249a65b9919ff580d78f44659957e1914494edb4288f8804b3836559086",
];

fn source(port: usize) -> Result<usize> {
    match port {
        1 => Ok(0),
        3 => Ok(1),
        _ => Err("unmeasured optical input"),
    }
}
fn builtin(rows: &Value, port: usize) -> bool {
    let Some(data) = rows["data"].as_array() else {
        return false;
    };
    let mut r = data.iter().filter(|v| v["inputPort"] == port);
    r.next().is_some_and(|v| {
        v["inputType"] == "hdmi" && v["ctrlType"] == 1 && v["sads"] == "" && v["sadb"] == ""
    }) && r.next().is_none()
}
// A non-selected input may retain the previous eARC speaker allocation.
// These two profiles keep those bytes and use exactly the same audio block.
const WITH_SPEAKERS: [&str; 2] = [
    "24bda84eaadedd8cd824a5677b5337ae9979284cabe2ae1c6a80d3205bf92946",
    "a2a9e90a8b6b2f9691396cfe069ba0e7e0482267bc2753ef5208d43bca0c4b22",
];
pub(super) fn limited(p: usize, digest: &str) -> bool {
    source(p).is_ok_and(|i| digest == TARGET[i] || digest == WITH_SPEAKERS[i])
}
fn write(port: usize, enable: bool) -> Result<()> {
    source(port)?;
    let mut fields = json!({"is_earc":enable,"hpd_reset":true});
    if enable {
        fields["earc_audio"] = json!(CORE)
    }
    luna(
        "publish",
        json!({"id":format!("HDMI_{port}"),"values":fields.to_string()}),
    )?;
    Ok(())
}
fn settled(up: &mut Option<u64>, sample: u64, good: bool) -> bool {
    if !good {
        *up = None;
        return false;
    }
    sample.saturating_sub(*up.get_or_insert(sample)) >= 620_000
}
fn apply(base: &Snapshot, id: u64, port: usize) -> Result<()> {
    let n = source(port)?;
    let prior = if id == 0 { STOCK[n] } else { BROAD[n] };
    let f = Frame::read(port)?;
    check(
        f.owner == id
            && isolated(&f)
            && menu()? == OPTICAL
            && services()? == base.services
            && cache()? == base.cache
            && link_pair(port, 2)? == [1, 1]
            && if id == 0 {
                absent()? && model()? == "TrueHD" && database()? == base.db
            } else {
                model()? == profile::TRIAL && database()? == [DB, profile::CHANGED]
            },
        "optical publication context",
    )?;
    if limited(port, &f.edid) {
        return Ok(());
    }
    let rows = controls()?;
    let dynamic = id != 0
        && matches!(
            f.edid.as_str(),
            STOCK1 | STOCK3 | profile::NEW1 | profile::NEW3
        )
        && [
            base.ports[port - 1].as_str(),
            [profile::NEW1, profile::NEW3][n],
        ]
        .contains(&f.edid.as_str())
        && profile::dynamic(&rows, true, port).is_ok();
    check(
        (dynamic || (f.edid == prior && builtin(&rows, port)))
            && edid(port)? == f.edid
            && owner()? == id
            && menu()? == OPTICAL,
        "optical input profile changed",
    )?;
    write(port, true)?;
    let start = now();
    let mut up = None;
    loop {
        let got = edid(port)?;
        let pins = link_pair(port, 2)?;
        if settled(&mut up, now(), limited(port, &got) && pins == [1, 1]) {
            break;
        }
        if now() - start > 3_200_000 {
            report(&json!({"unconfirmed":port,"got":got,"pins":pins,"controls":controls()?}))?;
            return Err("no core-only optical EDID");
        }
        sleep(85);
    }
    check(
        owner()? == id
            && menu()? == OPTICAL
            && cache()? == base.cache
            && isolated(&Frame::read(port)?),
        "profile unsettled",
    )?;
    report(&json!({"limited":port,"after_us":now()-start,"edid":edid(port)?,"dynamic":dynamic}))
}
pub(super) fn constrain(
    base: &Snapshot,
    id: u64,
    mut beat: impl FnMut() -> Result<()>,
) -> Result<()> {
    // Only the two measured sources are supported by this fixture. Never
    // touch the return socket or a newly attached, unmeasured source.
    check(
        cable(driver_index(4)?)? == 0 && base.receiver["port"] == 2,
        "unexpected source",
    )?;
    for port in [3, 1] {
        beat()?;
        apply(base, id, port)?;
    }
    beat()?;
    let p = ports()?;
    report(&json!({"optical_ports":p,"controls":controls()?}))?;
    check(
        limited(1, &p[0])
            && limited(3, &p[2])
            && p[1] == base.ports[1]
            && p[3] == if id == 0 { STOCK4 } else { crate::arc::WIDE[3] }
            && menu()? == OPTICAL
            && owner()? == id,
        "unexpected optical profiles",
    )
}
// If LG has already changed output, its own new selector takes priority.
// Otherwise withdraw only an exact optical profile we published.
pub(super) fn withdraw() -> Result<()> {
    for port in [3, 1] {
        let n = source(port)?;
        if menu()? != OPTICAL {
            return Ok(());
        }
        let held = edid(port)?;
        if held == WITH_SPEAKERS[n] {
            check(
                menu()? == OPTICAL && edid(port)? == held,
                "changed dynamic input",
            )?;
            let data = json!({"earc_audio":profile::EARLY,"hpd_reset":true}).to_string();
            luna(
                "publish",
                json!({"id":format!("HDMI_{port}"),"values":data}),
            )?;
            let deadline = now() + 2_600_000;
            while edid(port)? == held {
                check(now() < deadline, "dynamic input release")?;
                sleep(85)
            }
        } else if held == TARGET[n] {
            check(
                menu()? == OPTICAL && edid(port)? == TARGET[n],
                "optical selector changed",
            )?;
            write(port, false)?;
            let t = now();
            while edid(port)? == TARGET[n] {
                check(now() - t < 2_300_000, "selector release")?;
                sleep(85)
            }
        }
    }
    Ok(())
}
pub(super) fn rehearse() -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    check(base.enhanced, "expected eARC")?;
    stable_pcm(true, 0)?;
    let previous = guard::sound_history()?;
    let mut g = guard::armed_guard("--c5-optical-guard")?;
    let result = (|| {
        optical::select(true)?;
        optical::wait_optical(&mut g)?;
        profile::launch(3)?;
        sleep(2700);
        report(&json!({"before":ports()?,"controls":controls()?}))?;
        constrain(&base, 0, || g.send("tick"))?;
        report(&json!({"read_sources":true}))?;
        for _ in 0..10 {
            sleep(760);
            g.send("tick")?;
            let f = Frame::read(3)?;
            check(
                f.input1 == TARGET[0]
                    && f.edid == TARGET[1]
                    && isolated(&f)
                    && f.owner == 0
                    && !f.clocked()
                    && menu()? == OPTICAL,
                "unexpected carrier or EDID",
            )?;
        }
        withdraw()?;
        report(&json!({"withdrawn":ports()?}))?;
        Ok(())
    })();
    let done = g.finish("restored");
    let after = Snapshot::read()?;
    report(&json!({"stock":base==after,"guard":done.is_ok(),"result":result.err()}))?;
    done?;
    check(
        base == after && optical::history()? == previous,
        "profile restoration",
    )?;
    stable_pcm(true, 0)?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn publication_uses_a_single_timestamp_per_read() {
        let mut up = None;
        assert!(!settled(&mut up, 1, true));
        assert!(!settled(&mut up, 0, true));
        assert!(!settled(&mut up, 620000, true));
        assert!(settled(&mut up, 620001, true));
        assert!(!settled(&mut up, 620002, false));
        assert!(!settled(&mut up, 2000000, true));
    }
    #[test]
    fn optical_preserves_stock_and_adds_only_core() {
        let bytes: Vec<u8> = (0..CORE.len())
            .step_by(2)
            .map(|i| u8::from_str_radix(&CORE[i..i + 2], 16).unwrap())
            .collect();
        assert_eq!(bytes[0] as usize, 32 + bytes.len() - 1);
        let (s, tail) = bytes[1..].as_chunks::<3>();
        assert!(tail.is_empty());
        assert_eq!(
            s.iter().map(|b| b[0] >> 3).collect::<Vec<_>>(),
            [1, 2, 10, 7, 12]
        );
        assert_eq!(s[3], [0x3d, 4, 0xc0]);
        assert_eq!(
            CORE.replace("3d04c0", "").get(2..),
            Some("095707150750570701670407")
        );
        assert!(source(2).is_err() && source(4).is_err());
        let row = json!({"inputPort":1,"inputType":"hdmi","ctrlType":1,"sads":"","sadb":""});
        assert!(builtin(&json!({"data":[row]}), 1));
        assert!(!builtin(&json!({"data":[row,row]}), 1));
        assert!(!builtin(&json!({"data":[row]}), 3));
    }
}
