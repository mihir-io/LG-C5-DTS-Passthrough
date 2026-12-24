//! A preflight readback in the app can go stale as soon as LG opens a
//! viewer. Reconcile from the owner's normal ticks, never from the UI,
//! the badge process or a new service. No timer can authorize a write.
use super::*;
use crate::device::launcher::{
    syslog,
    trace::{record, Event},
};

fn desired(o: &Output, mode: &str, resident: bool) -> Option<Offer> {
    if o.route == Route::Suspend {
        return None;
    }
    match mode {
        "pcm" => return Some(Offer::Stock),
        "bitstream" => (),
        _ => return None,
    }
    Some(match o.route {
        Route::Earc if qualified(o) => Offer::Hd,
        Route::Earc if !o.confirmed || !o.core => Offer::Stock,
        Route::Earc if o.hd && resident => Offer::LimitedHd(o.receiver.ma_rates?),
        Route::Earc if resident => Offer::Core,
        // The installed launcher can start from eARC. Never promise a
        // decoder on an alternate output before that driver is verified.
        Route::Arc | Route::Optical | Route::Earc => {
            if resident {
                Offer::Core
            } else {
                Offer::Stock
            }
        }
        Route::Suspend => return None,
    })
}

fn offer_of(ad: edid::Advertised) -> Option<Offer> {
    match ad {
        edid::Advertised::NoDts => Some(Offer::Stock),
        edid::Advertised::Core => Some(Offer::Core),
        edid::Advertised::CoreAndHd => Some(Offer::Hd),
        _ => None,
    }
}

// A verified physical address is part of edid::build. Even if a service
// reports a stale cache, only accept the recognized variants of this
// port's own audio table. Never copy video data or a sibling port's SADs.
fn change(
    inputs: &Inputs<'_>,
    port: usize,
    sink: usize,
    data: &[u8],
    resident: bool,
) -> Result<Option<Action>> {
    if !(1..=4).contains(&port)
        || !(1..=4).contains(&sink)
        || port == sink
        || inputs.links[port - 1] != 1
    {
        return Ok(None);
    }
    let o = inputs.route;
    if o.route != Route::Optical && (o.sink != Some(sink) || inputs.links[sink - 1] != 1) {
        return Ok(None);
    }
    let mode = inputs.menu[format!("inputAudioFormatHDMI{port}")]
        .as_str()
        .unwrap_or("");
    let Some(target) = desired(o, mode, resident) else {
        return Ok(None);
    };
    make_change(inputs, port, sink, data, target)
}

// Roll back the additional core and limited-rate offers this version can
// produce. The normal eARC restore still owns its separate return-port check.
pub(super) fn withdraw(inputs: &Inputs<'_>, port: usize, data: &[u8]) -> Result<Option<Action>> {
    let Some(sink) = inputs.info["arcHDMIPort"]
        .as_u64()
        .filter(|p| (1..=4).contains(p))
    else {
        return Ok(None);
    };
    let sink = sink as usize;
    if !eligible(inputs, port, false)
        || port == sink
        || inputs.route.route == Route::Suspend
        || !matches!(
            edid::advertised(port, data)?,
            edid::Advertised::Core | edid::Advertised::LimitedHd
        )
    {
        return Ok(None);
    }
    make_change(inputs, port, sink, data, Offer::Stock)
}

fn make_change(
    inputs: &Inputs<'_>,
    port: usize,
    sink: usize,
    data: &[u8],
    target: Offer,
) -> Result<Option<Action>> {
    let o = inputs.route;
    let ad = edid::advertised(port, data)?;
    if offer_of(ad) == Some(target) {
        return Ok(None);
    }
    let (edit, after) = edid::build(port, data, target)?;
    if edit.unchanged() {
        return Ok(None);
    }
    let stock = edid::plan(port, data, Offer::Stock)?.target;
    let source = offer_of(ad)
        .or_else(|| {
            [0x44, 0x54]
                .into_iter()
                .map(Offer::LimitedHd)
                .find(|&a| edid::plan(port, data, a).is_ok_and(|e| e.unchanged()))
        })
        .ok_or("unrecognized DTS descriptors")?;
    check(
        edid::build(port, &after, source)?.1 == data,
        "nonreversible source",
    )?;
    let r = row(&inputs.controls["data"], "inputPort", port)?;
    check(r["inputType"] == "hdmi", "not HDMI")?;
    let builtin = r["ctrlType"] == 1 && r["sads"] == "" && r["sadb"] == "";
    let programmable = builtin && o.route == Route::Optical;
    if programmable {
        check(
            stock == "2c095707150750570701670407"
                && matches!(edit.speaker.as_str(), "" | "835f0000"),
            "unknown built-in audio",
        )?;
    } else {
        let t = row(&inputs.info["edidInfo"], "port", port)?;
        check(
            r["ctrlType"] == 2
                && t["dynamicEdid"] == true
                && r["sadb"] == edit.speaker
                && t["SADB"] == edit.speaker,
            "changing HDMI controls",
        )?;
        let known = |value: &Value| -> bool {
            value == &edit.original
                || value == &edit.target
                || value == &stock
                || edid::plan(port, data, Offer::Hd).is_ok_and(|e| value == &e.target)
                || edid::plan(port, data, Offer::Core).is_ok_and(|e| value == &e.target)
        };
        check(known(&r["sads"]) && known(&t["SADs"]), "unrecognized cache")?;
        check(
            match o.route {
                Route::Earc => {
                    matches!(
                        stock.as_str(),
                        profile::EARLY | "2c0f7f07150750570600670400"
                    ) && edit.speaker == "835f0000"
                }
                Route::Arc => stock == "26095707150750" && edit.speaker.is_empty(),
                Route::Optical => matches!(
                    stock.as_str(),
                    "2c095707150750570701670407" | profile::EARLY
                ),
                Route::Suspend => false,
            },
            "unexpected audio template",
        )?;
    }
    Ok(Some(Action {
        port,
        sink,
        source_level: inputs.links[port - 1],
        edit,
        builtin: programmable,
    }))
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Signal {
    links: [u8; 4],
    hashes: [String; 4],
    front: String,
    driver: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Review {
    signal: Signal,
    generation: String,
    menu: Value,
    route: Route,
    state: Value,
    changes: Vec<Action>,
}

#[derive(Default)]
struct History {
    // Reserve before sending, including errors and lost replies. A pulse
    // can itself change link state or make LG reissue the same bad EDID.
    last: Option<String>,
    pulses: [Option<u64>; 2],
    expected: Option<String>,
    verified: Option<(String, u64)>,
    retried: bool,
    selected: Option<bool>,
    suppressed: bool,
    disconnected: Option<u64>,
}

impl History {
    fn boundary(&mut self) {
        self.last = None;
        self.verified = None;
        self.retried = false;
    }

    fn observe(&mut self, at: u64, connected: bool, digest: &str, selected: bool) -> Option<Event> {
        if !connected {
            if at.saturating_sub(*self.disconnected.get_or_insert(at)) >= 3_000_000 {
                self.boundary();
                self.expected = None;
            }
            return None;
        }
        self.disconnected = None;
        if self
            .selected
            .replace(selected)
            .is_some_and(|old| old != selected)
        {
            self.boundary();
        }
        if let Some(expected) = self.expected.as_ref() {
            if expected == digest {
                self.verified = Some((digest.to_owned(), at));
                self.expected = None;
                return Some(Event::ProfileVerified);
            }
            if self.pulses[1].is_some_and(|t| at.saturating_sub(t) >= 4_000_000) {
                self.expected = None;
                return Some(Event::ProfileUnconfirmed);
            }
        }
        // Allow one later regression in an uninterrupted viewing session
        // only after a sustained good readback. Never spin on a rejected
        // write or reset the rolling pulse budget on a cable bounce.
        if let Some((good, since)) = &self.verified {
            if good != digest {
                self.verified = None;
            } else if !self.retried && at.saturating_sub(*since) >= 3_000_000 {
                self.last = None;
                self.retried = true;
                self.verified = None;
            }
        }
        None
    }

    fn reserve(&mut self, at: u64, front: &str, route: Route, a: &Action) -> bool {
        let key = format!(
            "{}:{:?}:{}:{}",
            front == a.port.to_string(),
            route,
            a.sink,
            a.edit.target
        );
        if self.last.as_ref() == Some(&key)
            || self.expected.is_some()
            || self.pulses[0].is_some_and(|t| at.saturating_sub(t) < 60_000_000)
        {
            if !self.suppressed {
                record(Event::ProfileSuppressed);
            }
            self.suppressed = true;
            return false;
        }
        self.last = Some(key);
        self.pulses = [self.pulses[1], Some(at)];
        self.verified = None;
        self.suppressed = false;
        self.expected = Some(a.edit.after.clone());
        true
    }
}

pub(super) fn active() -> Result<()> {
    let v = luna("power", json!({}))?;
    check(
        v["state"] == "Active" && v.get("processing").is_none(),
        "power changing",
    )
}
fn fresh(start: u64) -> Result<()> {
    check(
        now().saturating_sub(start) < 2_200_000,
        "stale profile review",
    )
}
fn signal(id: u64) -> Result<Signal> {
    let front = foreground()?;
    check(front != "transition" && owner()? == id, "input transition")?;
    Ok(Signal {
        links: levels()?,
        hashes: ports()?,
        front,
        driver: id,
    })
}
fn ready_output(f: &Frame, o: &Output) -> bool {
    match o.route {
        Route::Earc => f.arc_on == "0" && f.outputs.3[0] == "On",
        Route::Arc => f.output(false),
        Route::Optical => optical::isolated(f),
        Route::Suspend => false,
    }
}

fn safe_input(f: &Frame, front: &str, port: usize) -> bool {
    if front != port.to_string() {
        return true;
    }
    if f.hdmi[1] == "0" {
        return true;
    }
    // Some sources keep a two-channel PCM clock even at their home
    // screen. Defer the active input while an encoded track is playing.
    quiet_pcm(&f.hdmi[2], &f.decoders)
}
fn quiet_pcm(codec: &str, slots: &[[String; 6]]) -> bool {
    // The AMD link can hold an idle PCM carrier with no decoded channels.
    codec == "PCM"
        && slots.len() == 2
        && slots.iter().all(|d| {
            d[1] == "0"
                || (d[1] == "1"
                    && matches!(
                        (d[3].as_str(), d[4].as_str()),
                        ("PCM", "0" | "2") | ("UNKNOWN", "0")
                    ))
        })
}

fn inspect(start: u64, sig: Signal) -> Result<Review> {
    active()?;
    fresh(start)?;
    let menu = menu_all()?;
    fresh(start)?;
    let state = luna("state", json!({}))?;
    fresh(start)?;
    let info = luna("info", json!({}))?;
    let route = output(&state, &info, &menu, &sig.links)?;
    let sink = info["arcHDMIPort"]
        .as_u64()
        .filter(|p| (1..=4).contains(p))
        .ok_or("no return socket")? as usize;
    check(
        ready_output(&Frame::read(sink)?, &route),
        "no stable digital output",
    )?;
    fresh(start)?;
    let records = controls()?;
    let inputs = Inputs {
        menu: &menu,
        controls: &records,
        info: &info,
        links: sig.links,
        route: &route,
    };
    syslog::detail(
        "route",
        format_args!(
            "route={:?} sink={sink} core={} hd={} confirmed={}",
            route.route,
            u8::from(route.core),
            u8::from(route.hd),
            u8::from(route.confirmed)
        ),
    );
    let mut changes = Vec::new();
    for port in 1..=4 {
        if port == sink || sig.links[port - 1] != 1 {
            continue;
        }
        let data = image(port)?;
        check(sha(&data) == sig.hashes[port - 1], "EDID changed")?;
        // A malformed control record never authorizes a write to that port.
        if let Ok(Some(c)) = change(&inputs, port, sink, &data, sig.driver != 0) {
            changes.push(c);
        }
    }
    fresh(start)?;
    let generation = inputs.generation(&state, &services()?);
    // Complete the selected input first unless its stream is protected.
    changes.sort_by_key(|c| sig.front != c.port.to_string());
    fresh(start)?;
    Ok(Review {
        signal: sig,
        generation,
        menu,
        route: route.route,
        state: json!([
            state["audioDeviceType"],
            state["arcActivation"],
            state["advancedEarcCapability"]
        ]),
        changes,
    })
}

#[derive(Default)]
pub(in crate::device) struct ProfileWatch {
    signal: Option<Signal>,
    next: u64,
    stable: Tracker<Review>,
    history: [History; 4],
}
impl ProfileWatch {
    // The same owner that validates the recurring permission performs
    // the final check. An observation failure never retires the driver.
    pub(in crate::device) fn tick(&mut self, id: u64, authorized: impl Fn() -> bool) {
        if let Err(e) = self.review(id, authorized) {
            syslog::reason("profile_wait", e);
            self.stable.invalidate();
            self.next = now() + 4_000_000;
        }
    }
    fn review(&mut self, id: u64, authorized: impl Fn() -> bool) -> Result<()> {
        let start = now();
        let sig = signal(id)?;
        for (i, h) in self.history.iter_mut().enumerate() {
            if let Some(e) = h.observe(
                start,
                sig.links[i] == 1,
                &sig.hashes[i],
                sig.front == (i + 1).to_string(),
            ) {
                syslog::detail(
                    "profile_result",
                    format_args!("port={} result={e:?}", i + 1),
                );
                record(e);
            }
        }
        if self.signal.as_ref() == Some(&sig) && start < self.next {
            return Ok(());
        }
        let tags = sig
            .hashes
            .each_ref()
            .map(|h| h.get(..12).unwrap_or("unknown"));
        syslog::detail(
            "profiles",
            format_args!(
                "front={} links={}{}{}{} edid1={} edid2={} edid3={} edid4={} driver={}",
                sig.front,
                sig.links[0],
                sig.links[1],
                sig.links[2],
                sig.links[3],
                tags[0],
                tags[1],
                tags[2],
                tags[3],
                u8::from(id != 0)
            ),
        );
        self.signal = Some(sig.clone());
        // Read all service rows on a physical change, and periodically for
        // settings changes which did not affect a link or EDID.
        self.next = start + 8_000_000;
        let review = inspect(start, sig)?;
        let sig = &review.signal;
        if review.changes.is_empty() {
            self.stable.invalidate();
            return Ok(());
        }
        if !self.stable.see(now(), review.clone()) {
            self.next = 0;
            return Ok(());
        }
        fresh(start)?;
        check(
            model()? == profile::TRIAL && levels()? == sig.links,
            "changed HDMI route",
        )?;
        fresh(start)?;
        let state = luna("state", json!({}))?;
        check(
            review.state
                == json!([
                    state["audioDeviceType"],
                    state["arcActivation"],
                    state["advancedEarcCapability"]
                ]),
            "receiver changed",
        )?;
        fresh(start)?;
        check(menu_all()? == review.menu, "changed HDMI settings")?;
        fresh(start)?;
        check(foreground()? == sig.front, "changed viewer")?;
        fresh(start)?;
        active()?;
        for a in &review.changes {
            let frame = Frame::read(a.port)?;
            if !safe_input(&frame, &sig.front, a.port) {
                syslog::detail(
                    "profile_deferred",
                    format_args!("port={} reason=busy", a.port),
                );
                self.next = start + 2_000_000;
                continue;
            }
            check(
                frame.owner == id
                    && frame.edid == a.edit.before
                    && levels()? == sig.links
                    && owner()? == id
                    && authorized(),
                "profile no longer authorized",
            )?;
            fresh(start)?;
            if !self.history[a.port - 1].reserve(now(), &sig.front, review.route, a) {
                continue;
            }
            let mut value = json!({"earc_audio":a.edit.target,"hpd_reset":true});
            if a.builtin {
                value["is_earc"] = json!(true);
            }
            self.stable.invalidate();
            self.next = 0;
            syslog::detail(
                "profile_repair",
                format_args!(
                    "port={} builtin={} route={:?}",
                    a.port,
                    u8::from(a.builtin),
                    review.route
                ),
            );
            record(Event::ProfileRequested);
            // A reply does not prove publication. Read back the exact
            // predicted hardware image on subsequent ticks, including
            // after an ambiguous response. Only one port per transaction.
            let _ = luna(
                "publish",
                json!({"id":format!("HDMI_{}",a.port),"values":value.to_string()}),
            );
            break;
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests;
