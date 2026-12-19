//! Device access is restricted to this TV, the two measured HDMI arrangements,
//! and one temporary session. Host-side replay is independent of these modes.
mod audio;
mod driver;
mod edid;
mod guard;
mod io;
mod launcher;
mod live;
mod optical;
mod optical_profile;
mod profile;
mod resident;
mod standalone;
use super::{check, Result};
use audio::{counters, stable_pcm, Frame};
use io::*;
use serde_json::{json, Value};
use std::time::Duration;

const DB: &str = "e74060b8a3622884fda17a248fb1550e1361a79892206e012ca888ad0f66dcb5";
const FACTORY: &str = "d19a02a3319df62b7fe03b0bb51ee85d140a70b9cc9de2e20e30b863d31012de";
const STOCK3: &str = "2f3ae2a131c72dcc0f1417739d21b098e60119a0581c94ee9cdc20258cdad5f6";
const STOCK1: &str = "29809a6e4e6cc133d5440ee486b4fb1a656d4e5e46347e25dd36581d353bdb1a";
const STOCK4: &str = "d0d56b65bc6db99cb9c76678fefe5d12e0b889c65f513e8850ecb0d4ff721405";
const ORDINARY: [&str; 5] = [
    "external_arc",
    "passThrough",
    "on",
    "bitstream",
    "bitstream",
];
fn now() -> u64 {
    let t = rustix::time::clock_gettime(rustix::time::ClockId::Boottime);
    t.tv_sec as u64 * 1_000_000 + t.tv_nsec as u64 / 1000
}
fn sleep(ms: u64) {
    std::thread::sleep(Duration::from_millis(ms))
}
#[derive(serde::Serialize, serde::Deserialize, Clone, PartialEq, Debug)]
struct Snapshot {
    enhanced: bool,
    front: String,
    menu: [String; 5],
    display: [String; 2],
    pins: [u8; 2],
    model: String,
    db: [String; 2],
    ports: [String; 4],
    services: Value,
    cache: String,
    controls: Value,
    receiver: Value,
    owner: u64,
    absent: bool,
    taint: u64,
}
fn receiver() -> Result<(bool, Value)> {
    receiver_on("1")
}
fn selected_template<'a>(front: &str, templates: &[&'a str]) -> Result<&'a str> {
    let index = match front {
        "1" => 0,
        "2" => 1,
        "3" => 2,
        "4" => 3,
        _ => return Err("no selected HDMI template"),
    };
    templates
        .get(index)
        .copied()
        .ok_or("missing selected template")
}
fn receiver_on(front: &str) -> Result<(bool, Value)> {
    let s = luna("state", json!({}))?;
    let a = luna("info", json!({}))?;
    receiver_from(front, &s, &a)
}
fn receiver_from(front: &str, s: &Value, a: &Value) -> Result<(bool, Value)> {
    let enhanced = match s["arcActivation"].as_str() {
        Some("ARC") => false,
        Some("eARC") => true,
        _ => return Err("receiver unavailable"),
    };
    check(
        s["audioDeviceType"] == "arc" && a["arcHDMIPort"] == 2 && a["eARC"] == true,
        "unexpected HDMI sink",
    )?;
    let mut caps: Vec<_> = s["advancedEarcCapability"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|r| r["hexSAD"].as_str())
        .collect();
    caps.sort_unstable();
    if enhanced {
        check(
            caps == [
                "097f07", "0f7f07", "150750", "3e1fc0", "4d0200", "570600", "5f5401", "5f5401",
                "675400",
            ] && a["earcSADB"] == "835f0000",
            "OREI profile",
        )?;
    } else {
        check(
            s["arcProfile"] == "AC3"
                && s["earcCapability"] == json!(["DD", "PCM"])
                && a["earcSADB"] == "",
            "Yamaha ARC profile",
        )?;
    }
    let mut templates = Vec::new();
    for p in 1..=4 {
        let rows = a["edidInfo"].as_array().ok_or("receiver templates")?;
        let r = rows
            .iter()
            .find(|v| v["port"] == p)
            .ok_or("missing template")?;
        check(
            rows.len() == 4 && r["SADB"] == a["earcSADB"] && r["dynamicEdid"] == true,
            "non-dynamic template",
        )?;
        templates.push(r["SADs"].as_str().ok_or("audio descriptors")?);
    }
    check(
        a["earcSADs"] == selected_template(front, &templates)?,
        "sink template",
    )?;
    Ok((
        enhanced,
        json!({"port":a["arcHDMIPort"],"templates":templates,"caps":caps,"profile":s["arcProfile"],"activation":s["arcActivation"],"capabilities":s["earcCapability"]}),
    ))
}
fn baseline_links(enhanced: bool) -> [&'static str; 4] {
    if enhanced {
        [
            STOCK1,
            "079c8d7d2c9052c897728e78355d111fb7d0ea079bf938bb161ab5d810cd4bbe",
            STOCK3,
            STOCK4,
        ]
    } else {
        [
            crate::arc::STOCK[0],
            "e406c2e79ca9c8e9f346a6b97db5f5f1abaefdebf4ee118730a67abba6d7f4ca",
            crate::arc::STOCK[1],
            STOCK4,
        ]
    }
}
impl Snapshot {
    fn read() -> Result<Self> {
        Self::capture(false)
    }
    fn capture(selected: bool) -> Result<Self> {
        let start = now();
        let front = foreground()?;
        let id = owner()?;
        let (enhanced, receiver) = if selected {
            receiver_on(&front)?
        } else {
            receiver()?
        };
        let r = Self {
            enhanced,
            front,
            menu: menu()?,
            display: display()?,
            pins: pins()?,
            model: model()?,
            db: database()?,
            ports: ports()?,
            services: services()?,
            cache: cache()?,
            controls: controls()?,
            receiver,
            owner: id,
            absent: absent()?,
            taint: number("/proc/sys/kernel/tainted")?,
        };
        check(
            foreground()? == r.front && owner()? == id && now() - start < 4_000_000,
            "snapshot changed or too slow",
        )?;
        Ok(r)
    }
    fn stock(&self) -> Result<()> {
        check(
            self.absent
                && self.owner == 0
                && self.front == "1"
                && self.menu == ORDINARY
                && self.pins == [1, 1],
            "stock HDMI route",
        )?;
        check(
            self.ports == baseline_links(self.enhanced)
                && self.model == "TrueHD"
                && self.db == [DB, FACTORY],
            "stock profile",
        )?;
        check(self.display == ["on", "4k"], "HDMI 3 display settings")?;
        let sad = if self.enhanced {
            "2c0f7f07150750570600675400"
        } else {
            "26095707150750"
        };
        check(
            self.receiver["templates"][0] == sad && self.receiver["templates"][2] == sad,
            "stock receiver templates",
        )?;
        for port in [1, 3] {
            let list = self.controls["data"].as_array().ok_or("EDID records")?;
            check(
                list.iter()
                    .filter(|v| v["inputPort"] == port && v["ctrlType"] == 2 && v["sads"] == sad)
                    .count()
                    == 1,
                "stale source record",
            )?;
        }
        Ok(())
    }
}
fn inspect() -> Result<()> {
    system()?;
    let s = Snapshot::read()?;
    let f = Frame::read(1)?;
    let route = f.route(
        &s.front,
        &s.menu,
        s.pins,
        if s.owner == 0 {
            0
        } else {
            counters()?["hd_status_accepts"]
        },
    )?;
    let stock = s
        .stock()
        .and_then(|_| stable_pcm(s.enhanced, 0).map(|_| ()))
        .err();
    report(&json!({"at":now(),"snapshot":s,"frame":f,"route":route,"stock_error":stock}))
}
fn session(
    test: impl FnOnce(&Snapshot, u64, u64, &mut guard::Guard, &mut guard::Guard) -> Result<()>,
) -> Result<()> {
    prepared_session(false, test)
}
fn prepared_session(
    native: bool,
    test: impl FnOnce(&Snapshot, u64, u64, &mut guard::Guard, &mut guard::Guard) -> Result<()>,
) -> Result<()> {
    system()?;
    let base = Snapshot::read()?;
    base.stock()?;
    stable_pcm(base.enhanced, 0)?;
    driver::compatible()?;
    let mut profile_owner = guard::armed_guard(if native {
        "--c5-native-guard"
    } else {
        "--c5-model-guard"
    })?;
    let result = (|| {
        if native {
            standalone::prepare(&base, &mut profile_owner)?;
        } else {
            profile::activate(&base)?;
        }
        profile_owner.send("tick")?;
        let mut driver = guard::armed_guard("--c5-driver-guard")?;
        let body = (|| {
            driver.expect("active", 14000)?;
            let window = now();
            let id = owner()?;
            check(id != 0, "driver not present")?;
            profile_owner.send("tick")?;
            let active = test(&base, id, window, &mut profile_owner, &mut driver);
            let back = profile::home().and_then(|_| stable_pcm(base.enhanced, id));
            active?;
            back?;
            Ok(())
        })();
        let stopped = driver.finish("removed");
        stopped?;
        body
    })();
    let restored = profile_owner.finish("restored");
    let final_state = Snapshot::read()?;
    check(
        final_state == base && stable_pcm(base.enhanced, 0)?.pcm(base.enhanced),
        "independent stock comparison",
    )?;
    report(
        &json!({"stock":true,"driver_absent":absent()?,"result":result.err(),"model_guard":restored.is_ok()}),
    )?;
    restored?;
    result
}
fn pcm_trial() -> Result<()> {
    session(|s, id, at, mg, dg| {
        let mut handle = None;
        crate::dispatch(
            &mut handle,
            crate::Input {
                owner: id,
                at: now(),
                event: crate::Event::Open {
                    mode: if s.enhanced {
                        crate::Mode::Earc
                    } else {
                        crate::Mode::Arc
                    },
                    window: at,
                },
            },
        )?;
        let frame = stable_pcm(s.enhanced, id)?;
        for _ in 0..8 {
            check(owner()? == id, "owner")?;
            let stats = counters()?;
            check(
                stats["hd_status_accepts"] == 0 && stats["input_starts"] == 0,
                "unexpected PCM activity",
            )?;
            crate::dispatch(
                &mut handle,
                crate::Input {
                    owner: id,
                    at: now(),
                    event: crate::Event::Stats { stats },
                },
            )?;
            mg.send("tick")?;
            dg.send("tick")?;
            sleep(140);
        }
        check(
            stable_pcm(s.enhanced, id)?.underflow()? == frame.underflow()?,
            "PCM underflow",
        )?;
        if s.enhanced {
            crate::dispatch(
                &mut handle,
                crate::Input {
                    owner: id,
                    at: now(),
                    event: crate::Event::Close,
                },
            )?;
        }
        report(&json!({"active":id,"pcm":true,"checks":8}))
    })
}
fn recovery_check() -> Result<()> {
    system()?;
    let s = Snapshot::read()?;
    s.stock()?;
    stable_pcm(s.enhanced, 0)?;
    let g = guard::armed_guard("--c5-model-guard")?;
    g.finish("restored")?;
    check(s == Snapshot::read()?, "guard changed stock")?;
    report(&json!({"guard":true,"stock":true}))
}
pub(super) fn boot() -> Result<()> {
    launcher::app::boot()
}
pub(super) fn run(mode: &str) -> Result<()> {
    match mode {
        "--c5-app" => launcher::app::dispatch(),
        mode if mode.starts_with("--c5-launch") => launcher::dispatch(mode),
        "--c5-edid-replay" => edid::replay(),
        "--c5-generate-replay" => standalone::generate_replay(),
        "--c5-first-replay" => standalone::first_replay(),
        "--c5-handoff-replay" => standalone::handoff_replay(),
        "--c5-route-replay" => standalone::replay(),
        "--c5-restore-replay" => edid::restore_replay(),
        "--c5-watch" => standalone::watch(false),
        "--c5-native-check" => standalone::rehearsal(),
        "--c5-native-run" => prepared_session(true, live::independent),
        "--c5-native-guard" => guard::model_guard(true),
        "--c5-survey" => standalone::watch(true),
        "--c5-edid-audit" => standalone::exercise(false),
        "--c5-edid-exercise" => standalone::exercise(true),
        "--c5-edid-release" => standalone::release_guard(true),
        "--c5-edid-dry-release" => standalone::release_guard(false),
        "--c5-inspect" => inspect(),
        "--c5-idle-check" => driver::idle::prepare(),
        "--c5-late-check" => driver::late::rehearse(),
        "--c5-rejoin-check" => driver::late::local::rehearse(),
        "--c5-rejoin-observe" => driver::late::local::observe(),
        "--c5-rejoin-once" => driver::late::local::once(),
        "--c5-rejoin-trial" => driver::late::local::trial(false),
        "--c5-rejoin-secondary" => driver::late::local::trial(true),
        #[cfg(feature = "boot-lab")]
        "--c5-boot-gap" | "--c5-boot-gap-extra" => driver::late::local::trial(true),
        "--c5-first-stream" => driver::late::local::first_stream(),
        "--c5-first-guard" => driver::late::local::restore(driver::late::local::Trial::First),
        "--c5-first-driver" => driver::late::local::hold(driver::late::local::Trial::First),
        "--c5-rejoin-guard" => driver::late::local::restore(driver::late::local::Trial::Short),
        "--c5-rejoin-driver" => driver::late::local::hold(driver::late::local::Trial::Short),
        "--c5-endurance" => driver::late::local::endurance(),
        "--c5-endurance-guard" => {
            driver::late::local::restore(driver::late::local::Trial::Endurance)
        }
        "--c5-endurance-driver" => driver::late::local::hold(driver::late::local::Trial::Endurance),
        "--c5-standby" => driver::late::local::standby(),
        "--c5-standby-guard" => driver::late::local::restore(driver::late::local::Trial::Standby),
        "--c5-standby-driver" => driver::late::local::hold(driver::late::local::Trial::Standby),
        "--c5-late-model" => driver::late::model_hold(),
        "--c5-late-core" => driver::late::hold(false),
        "--c5-late-hd" => driver::late::hold(true),
        "--c5-late-test" => driver::late::trial(),
        "--c5-idle-test" => driver::idle::trial(),
        "--c5-idle-guard" => driver::idle::hold(),
        "--c5-optical-guard" => optical::watchdog(),
        "--c5-optical-route-guard" => optical::route_guard(),
        "--c5-optical-dts" => optical::probe(None),
        "--c5-optical-dark-core" => optical::probe(Some(false)),
        "--c5-optical-dark-ma" => optical::probe(Some(true)),
        "--c5-optical-audit" => driver::rehearsal(true),
        "--c5-optical-profile" => optical_profile::rehearse(),
        "--c5-optical-pcm" => optical::control(false),
        "--c5-optical-ac3" => optical::control(true),
        "--c5-input-guard" => guard::input_guard(),
        "--c5-sync" => profile::sync_stock(),
        "--c5-driver-guard" => guard::driver_guard(),
        "--c5-model-guard" => guard::model_guard(false),
        "--c5-setting-guard" => guard::setting_guard(),
        "--c5-auto-guard" => guard::direct_guard(guard::Excursion::Auto),
        "--c5-speaker-guard" => guard::direct_guard(guard::Excursion::Speaker),
        "--c5-arc-auto" => {
            session(|b, id, t, p, d| live::menu_test(b, id, t, p, d, guard::Excursion::Auto))
        }
        "--c5-arc-speaker" => {
            session(|b, id, t, p, d| live::menu_test(b, id, t, p, d, guard::Excursion::Speaker))
        }
        "--c5-recovery-check" => recovery_check(),
        "--c5-pcm" => pcm_trial(),
        "--c5-trial" => session(live::trial),
        "--c5-switch" => session(live::switch),
        "--c5-toggle" => session(live::toggle),
        "--c5-resident" => session(live::watch),
        "--c5-output-test" => session(|s, id, t, p, d| live::outputs(s, id, t, p, d, false)),
        "--c5-output-live" => session(|s, id, t, p, d| live::outputs(s, id, t, p, d, true)),
        "--c5-rehearse" => driver::rehearsal(false),
        "--c5-audit" => driver::rehearsal(true),
        "--c5-guard-test" => guard::rehearse(),
        "--c5-dry-guard" => guard::dry_guard(),
        _ => Err("unknown C5 mode"),
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn select_template_by_hdmi_socket() {
        let templates = ["front", "return", "pc", "empty"];
        for (index, name) in templates.iter().enumerate() {
            assert_eq!(
                selected_template(&(index + 1).to_string(), &templates),
                Ok(*name)
            );
        }
        assert!(selected_template("4", &templates[..3]).is_err());
        assert!(selected_template("home", &templates).is_err());
    }
    #[test]
    fn edid_parser() {
        let mut b = [0u8; 256];
        b[1..7].fill(255);
        b[126] = 1;
        b[127] = 5;
        let rows = b
            .chunks(16)
            .enumerate()
            .map(|(i, r)| {
                format!(
                    "[0x{i:02x}] | {}\n",
                    r.iter().map(|n| format!("[0x{n:02x}]")).collect::<String>()
                )
            })
            .collect::<String>();
        assert_eq!(edid_bytes(&rows).unwrap(), b);
        assert!(edid_bytes(&rows.replacen("[0xff]", "[0xfe]", 1)).is_err());
        assert!(edid_bytes(&rows.replacen("[0x00]", "[0x06]", 1)).is_err());
        assert!(edid_bytes(&rows[..48]).is_err());
    }
    #[test]
    fn clock_and_hash() {
        let t = now();
        sleep(2);
        assert!(now() > t);
        assert_eq!(
            sha(b"abc"),
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        );
    }
}
