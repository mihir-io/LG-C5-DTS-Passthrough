//! The lab observer remains read-only. The installed owner can reconcile
//! individual source profiles while it holds a valid launch permission.
use super::*;
mod exercise;
mod generate;
mod native;
mod policy;
mod receiver;
mod refresh;
use edid::{Edit, Offer};
pub(super) use exercise::{exercise, release_guard};
pub(super) use generate::first_replay;
pub(super) use generate::handoff_replay;
pub(super) use generate::replay as generate_replay;
pub(super) use native::recovery_route;
pub(super) use native::{listen, prepare, rehearsal};
pub(super) use policy::replay;
use receiver::Receiver;
pub(super) use refresh::{read_inputs, withdraw_boot, InputsCheck};
pub(super) use refresh::{restore_installed, switch_all, verify_restored};

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(rename_all = "snake_case")]
enum Route {
    Earc,
    Arc,
    Optical,
    Suspend,
}

#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
struct Output {
    route: Route,
    sink: Option<usize>,
    receiver: Receiver,
    core: bool,
    hd: bool,
    // A receiver which doesn't report DTS and an optical receiver both
    // need explicit evidence outside the CTA block. Never infer it from DD.
    confirmed: bool,
}

fn output(s: &Value, a: &Value, m: &Value, levels: &[u8; 4]) -> Result<Output> {
    let port = a["arcHDMIPort"]
        .as_u64()
        .filter(|v| (1..=4).contains(v))
        .map(|n| n as usize);
    let mut out = Output {
        route: Route::Suspend,
        sink: None,
        receiver: Receiver::default(),
        core: false,
        hd: false,
        confirmed: false,
    };
    let arc = m["soundOutput"] == "external_arc";
    if arc {
        out.sink = port;
    }
    if m["soundOutputDigital"] != "passThrough" {
        return Ok(out);
    }
    if m["soundOutput"] == "external_optical" {
        out.route = Route::Optical;
        out.core = true;
        return Ok(out);
    }
    if !arc || s["audioDeviceType"] != "arc" || port.is_none_or(|p| levels[p - 1] != 1) {
        return Ok(out);
    }
    let enhanced = match s["arcActivation"].as_str() {
        Some("eARC") if a["eARC"] == true && m["eArcSupport"] == "on" => true,
        Some("ARC") => false,
        _ => return Ok(out),
    };
    let receiver = if !enhanced && s["advancedEarcCapability"].is_null() {
        Receiver::default()
    } else {
        Receiver::parse(&s["advancedEarcCapability"])?
    };
    out.receiver = receiver;
    out.route = if enhanced { Route::Earc } else { Route::Arc };
    out.core = receiver.core_48 || !enhanced;
    // A regular ARC connection can leave the previous eARC report in
    // place. Keep the rows for diagnostics only until independently verified.
    out.confirmed = enhanced && receiver.core_48;
    out.hd = enhanced && receiver.core_48 && receiver.ma_rates.is_some();
    Ok(out)
}

fn menu_all() -> Result<Value> {
    let r = luna(
        "menu",
        json!({"category":"sound","keys":["soundOutput","soundOutputDigital","eArcSupport",
        "inputAudioFormatHDMI1","inputAudioFormatHDMI2","inputAudioFormatHDMI3","inputAudioFormatHDMI4"]}),
    )?;
    let s = &r["settings"];
    for k in ["soundOutput", "soundOutputDigital", "eArcSupport"] {
        check(s[k].is_string(), "sound settings missing")?;
    }
    Ok(s.clone())
}

fn levels() -> Result<[u8; 4]> {
    let mut links = [0; 4];
    for (i, v) in links.iter_mut().enumerate() {
        *v = cable(driver_index(i + 1)?)?;
    }
    Ok(links)
}

#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
struct Port {
    number: usize,
    present: bool,
    role: &'static str,
    digest: String,
    advertised: edid::Advertised,
    edit: Option<Edit>,
}

struct Inputs<'a> {
    menu: &'a Value,
    controls: &'a Value,
    info: &'a Value,
    links: [u8; 4],
    route: &'a Output,
}

fn row<'a>(list: &'a Value, key: &str, p: usize) -> Result<&'a Value> {
    let mut rows = list
        .as_array()
        .ok_or("missing EDID list")?
        .iter()
        .filter(|r| r[key] == p);
    let r = rows.next().ok_or("missing EDID entry")?;
    check(rows.next().is_none(), "ambiguous EDID entry")?;
    Ok(r)
}
impl Inputs<'_> {
    fn generation(&self, state: &Value, services: &Value) -> String {
        sha(json!([
            services,
            self.menu,
            self.links,
            state["arcActivation"],
            state["advancedEarcCapability"],
            self.info["edidInfo"],
            self.controls
        ])
        .to_string()
        .as_bytes())
    }

    // Preserve the driver readback even if LG's control record is stale.
    // In particular, an HD offer on a limited output must remain visible.
    fn inspect(&self, number: usize, data: &[u8]) -> Port {
        self.port(number, data).unwrap_or_else(|role| Port {
            number,
            present: self.links[number - 1] == 1,
            role,
            digest: sha(data),
            advertised: edid::advertised(number, data).unwrap_or(edid::Advertised::Unknown),
            edit: None,
        })
    }

    fn port(&self, number: usize, data: &[u8]) -> Result<Port> {
        let o = self.route;
        check((1..=4).contains(&number), "source port")?;
        let mut port = Port {
            number,
            present: self.links[number - 1] == 1,
            role: "suspended",
            digest: sha(data),
            advertised: edid::advertised(number, data).unwrap_or(edid::Advertised::Unknown),
            edit: None,
        };
        port.role = if Some(number) == o.sink {
            "return_channel"
        } else if !port.present {
            "disconnected"
        } else if self.menu[format!("inputAudioFormatHDMI{number}")] != "bitstream" {
            "pcm_or_unknown"
        } else if o.route == Route::Suspend {
            "suspended"
        } else if !o.core {
            "unsupported_sink"
        } else {
            // Keep the historical LG profile recognizable for the bounded
            // experiment. Other receivers must never inherit that expansion.
            let offer = if o.hd
                && o.receiver.measured_pair
                && port.advertised != edid::Advertised::LimitedHd
            {
                Offer::Hd
            } else if o.hd {
                Offer::LimitedHd(o.receiver.ma_rates.ok_or("missing HD evidence")?)
            } else {
                Offer::Core
            };
            let edit = edid::plan(number, data, offer)?;
            // The input's checksum-verified EDID is authoritative. A
            // disabled or stale cache entry cannot justify pulsing HPD.
            if edit.unchanged() {
                port.role = "already_published";
                port.edit = Some(edit);
                return Ok(port);
            }
            let r = row(&self.controls["data"], "inputPort", number)?;
            check(r["inputType"] == "hdmi", "control input")?;
            let role = if o.route == Route::Optical {
                check(
                    r["ctrlType"] == 1
                        && r["sads"] == ""
                        && r["sadb"] == ""
                        && matches!(
                            edit.original.as_str(),
                            "2c095707150750570701670407" | "320957071507505707013d1ec05f7e07670407"
                        ),
                    "unknown optical selector",
                )?;
                "builtin_core_candidate"
            } else {
                let t = row(&self.info["edidInfo"], "port", number)?;
                if o.hd
                    && r["ctrlType"] == 2
                    && t["dynamicEdid"] == true
                    && r["sadb"] == edit.speaker
                    && t["SADB"] == edit.speaker
                    && t["SADs"] == edit.target
                    && (r["sads"] == edit.original || r["sads"] == edit.target)
                {
                    port.role = "awaiting_selection";
                    port.edit = Some(edit);
                    return Ok(port);
                }
                check(
                    r["ctrlType"] == 2
                        && t["dynamicEdid"] == true
                        && r["sads"] == edit.original
                        && r["sadb"] == edit.speaker
                        && t["SADs"] == edit.original
                        && t["SADB"] == edit.speaker,
                    "unsettled dynamic template",
                )?;
                if o.hd {
                    "dynamic_hd_candidate"
                } else {
                    "dynamic_core_candidate"
                }
            };
            port.edit = Some(edit);
            role
        };
        Ok(port)
    }
}

#[derive(Clone, Debug, PartialEq, Eq, serde::Serialize)]
struct View {
    front: String,
    output: Output,
    ports: Vec<Port>,
    model: String,
    driver: u64,
    transport: bool,
    // Replacing an upstream template or restarting a service invalidates
    // any in-flight plan even if the foreground source is unchanged.
    generation: String,
}

fn observe() -> Result<View> {
    observe_for(None)
}

// For late recovery, apply the exact session and the capability checks
// to the same fresh readings. Keep the two-sided link, settings, driver
// and foreground checks. Never reuse an observation across mixer requests.
fn observe_for(expected: Option<&Snapshot>) -> Result<View> {
    let at = now();
    let front = foreground()?;
    let settings = menu_all()?;
    let links = levels()?;
    let state = luna("state", json!({}))?;
    let info = luna("info", json!({}))?;
    let records = controls()?;
    let model = model()?;
    let driver = owner()?;
    let output = output(&state, &info, &settings, &links)?;
    let inputs = Inputs {
        menu: &settings,
        controls: &records,
        info: &info,
        links,
        route: &output,
    };
    let mut ports = Vec::new();
    for p in 1..=4 {
        let x = text(&format!("/proc/lg/hdmi20/port{}/edid", driver_index(p)?))?;
        let b = edid_bytes(&x)?;
        ports.push(inputs.inspect(p, &b));
    }
    let transport = if let Ok(n @ 1..=4) = front.parse::<usize>() {
        let f = Frame::read(n)?;
        check(
            f.owner == driver && f.edid == ports[n - 1].digest,
            "stream owner changed",
        )?;
        links[n - 1] == 1
            && f.clocked()
            && match output.route {
                Route::Earc => f.output(true),
                Route::Arc => f.output(false),
                Route::Optical => optical::isolated(&f),
                Route::Suspend => false,
            }
    } else {
        false
    };
    let units = services()?;
    if let Some(s) = expected {
        let (enhanced, receiver) = receiver_from(&front, &state, &info)?;
        check(
            front == s.front
                && menu_from(&settings)? == s.menu
                && units == s.services
                && model == s.model
                && enhanced == s.enhanced
                && receiver == s.receiver
                && ports.iter().map(|p| &p.digest).eq(s.ports.iter()),
            "recovery observation changed",
        )?;
    }
    let generation = inputs.generation(&state, &units);
    check(
        front == foreground()?
            && links == levels()?
            && settings == menu_all()?
            && driver == owner()?
            && now() - at < 4_000_000,
        "sample changed or expired",
    )?;
    Ok(View {
        front,
        output,
        ports,
        model,
        driver,
        transport,
        generation,
    })
}

// There is no overall deadline for source discovery. Require two matching
// fresh samples before acknowledging a new source, route or receiver.
// Losing even one observation invalidates all pending stability evidence.
struct Tracker<T> {
    previous: Option<(T, u64, u64)>,
    stable: bool,
    epoch: u64,
    failures: u32,
}
impl<T> Default for Tracker<T> {
    fn default() -> Self {
        Self {
            previous: None,
            stable: false,
            epoch: 0,
            failures: 0,
        }
    }
}
impl<T: Eq + Clone> Tracker<T> {
    fn see(&mut self, at: u64, v: T) -> bool {
        self.failures = 0;
        if let Some((old, start, last)) = &mut self.previous {
            if old == &v && at > *last && at - *last <= 12_000_000 {
                *last = at;
                self.stable = at - *start >= 620_000;
                return self.stable;
            }
        }
        self.stable = false;
        self.epoch = self.epoch.saturating_add(1);
        self.previous = Some((v, at, at));
        false
    }
    fn invalidate(&mut self) -> u64 {
        self.stable = false;
        self.previous = None;
        self.failures = (self.failures + 1).min(6);
        (500u64 << self.failures).min(30_000)
    }
}
pub(super) fn watch(survey: bool) -> Result<()> {
    system()?;
    let mut tracker = Tracker::default();
    let mut count = 0u64;
    let mut last = None;
    loop {
        let start = now();
        let (event, delay) = match observe() {
            Ok(view) => {
                let event = policy::sample(&mut tracker, now(), &view);
                (event, if tracker.stable && !survey { 5000 } else { 750 })
            }
            Err(e) => (json!({"waiting":e}), tracker.invalidate()),
        };
        if survey || last.as_ref() != Some(&event) {
            report(&json!({"observation":event,"elapsed_us":now()-start,"read_only":true}))?;
            last = Some(event);
        }
        count = count.saturating_add(1);
        if survey && count == 5 {
            return check(tracker.stable, "survey never settled");
        }
        sleep(delay);
    }
}

#[cfg(test)]
mod tests;
