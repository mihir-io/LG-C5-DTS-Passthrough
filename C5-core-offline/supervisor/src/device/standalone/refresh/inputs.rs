//! Compare live EDIDs and the output policy every pass. An unchanged, fully
//! verified scan needs no link probes, LG control rows or hotplug requests.
use super::*;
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
        || inputs.route.sink == Some(port)
        || inputs.links[port - 1] > 1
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
        || inputs.route.sink == Some(port)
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

// eARC re-negotiation updates the dynamic templates even on inputs
// whose active selector remains built-in. Compare their non-DTS base.
fn known_dynamic(value: &Value) -> bool {
    let Some(raw) = value
        .as_str()
        .filter(|v| v.len() <= 64)
        .and_then(|v| decode(v).ok())
    else {
        return false;
    };
    if !matches!(
        edid::advertised_audio(&raw),
        Ok(edid::Advertised::NoDts
            | edid::Advertised::CoreAndHd
            | edid::Advertised::Core
            | edid::Advertised::LimitedHd)
    ) {
        return false;
    }
    edid::audio_for(&raw, Offer::Stock).is_ok_and(|v| {
        matches!(
            edid::hex(&v).as_str(),
            profile::EARLY | "2c0f7f07150750570600670400"
        )
    })
}

// LG's live list can omit even a powered input. Only a missing row
// permits using the per-socket dynamic template. A duplicate, stale
// speaker layout or an unrelated output's cache is never a substitute.
pub(super) fn control(inputs: &Inputs<'_>, port: usize) -> Result<Value> {
    match row(&inputs.controls["data"], "inputPort", port) {
        Ok(value) => return Ok(value.clone()),
        Err("missing EDID entry") => (),
        Err(e) => return Err(e),
    }
    let mut list = inputs.controls["deviceInfo"]
        .as_array()
        .ok_or("missing device list")?
        .iter()
        .filter(|v| v["inputPort"] == port && v["outputType"] == "external_arc");
    let d = list.next().ok_or("missing port template")?;
    let t = row(&inputs.info["edidInfo"], "port", port)?;
    check(
        list.next().is_none()
            && d["inputType"] == "hdmi"
            && t["inputType"] == "hdmi"
            && t["dynamicEdid"] == true
            && d["dynamicEdid"] == true
            && d["SADB"] == t["SADB"]
            && d["SADs"] == t["SADs"]
            && d["SADs"].is_string()
            && d["SADB"].is_string(),
        "unconfirmed port template",
    )?;
    Ok(json!({"inputPort":port,"inputType":"hdmi","ctrlType":2,"sads":d["SADs"],"sadb":d["SADB"]}))
}

fn make_change(
    inputs: &Inputs<'_>,
    port: usize,
    sink: usize,
    data: &[u8],
    target: Offer,
) -> Result<Option<Action>> {
    prepare_change(inputs, port, sink, data, target, false)
}

// An explicit user operation requests one hotplug on every port, even
// for an unchanged offer and even if the 5 V pin is currently low.
pub(super) fn forced(
    inputs: &Inputs<'_>,
    port: usize,
    sink: usize,
    data: &[u8],
    enable: bool,
) -> Result<Action> {
    check(
        (1..=4).contains(&port) && (1..=4).contains(&sink) && inputs.links[port - 1] <= 1,
        "invalid HDMI socket",
    )?;
    let mode = inputs.menu[format!("inputAudioFormatHDMI{port}")]
        .as_str()
        .ok_or("missing input policy")?;
    let offer = desired(inputs.route, mode, false).ok_or("unknown input policy")?;
    let target = if enable { offer } else { Offer::Stock };
    prepare_change(inputs, port, sink, data, target, true)?.ok_or("missing forced profile")
}

fn prepare_change(
    inputs: &Inputs<'_>,
    port: usize,
    sink: usize,
    data: &[u8],
    target: Offer,
    force: bool,
) -> Result<Option<Action>> {
    let o = inputs.route;
    let ad = edid::advertised(port, data)?;
    if !force && offer_of(ad) == Some(target) {
        return Ok(None);
    }
    let (edit, after) = edid::build(port, data, target)?;
    if !force && edit.unchanged() {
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
    let r = control(inputs, port)?;
    check(r["inputType"] == "hdmi", "not HDMI")?;
    let builtin = r["ctrlType"] == 1 && r["sads"] == "" && r["sadb"] == "";
    // A dormant input can use LG selectors 9/19 (no speaker block)
    // even with eARC active. deviceInfo describes its *available* dynamic
    // table, not its selected one. Match the separate built-in row too.
    let fixed = port != sink
        && stock == "2c095707150750570701670407"
        && edit.speaker.is_empty()
        && matches!(o.route, Route::Optical | Route::Earc)
        && match row(&inputs.controls["data"], "inputPort", port) {
            Ok(_) => builtin,
            Err("missing EDID entry") => {
                let mut rows = inputs.controls["deviceInfo"]
                    .as_array()
                    .ok_or("missing templates")?
                    .iter()
                    .filter(|x| x["inputPort"] == port && x["outputType"] == "dont_care");
                let v = rows.next().ok_or("missing built-in profile")?;
                rows.next().is_none()
                    && v["dynamicEdid"] == false
                    && v["inputType"] == "hdmi"
                    && v["SADs"] == ""
                    && v["SADB"] == ""
                    && r["sadb"] == "835f0000"
                    && known_dynamic(&r["sads"])
            }
            _ => false,
        };
    let programmable = fixed || (builtin && o.route == Route::Optical);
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
                    "2c095707150750570701670407" | profile::EARLY | "2c0f7f07150750570600670400"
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
        optical: o.route == Route::Optical,
    }))
}

pub(super) fn active() -> Result<()> {
    let v = luna("power", json!({}))?;
    check(
        v["state"] == "Active" && v.get("processing").is_none(),
        "power changing",
    )
}

pub(in crate::device) type Images = [Result<Vec<u8>>; 4];

fn read_all(mut read: impl FnMut(usize) -> Result<Vec<u8>>) -> Images {
    std::array::from_fn(|i| {
        let b = read(i + 1)?;
        edid::advertised(i + 1, &b)?;
        Ok(b)
    })
}
pub(in crate::device) fn read_inputs() -> Images {
    read_all(image)
}

// These are shared reads for the whole TV. A settings-only change or a
// different eARC receiver invalidates the fast path, even with identical EDIDs.
#[derive(PartialEq)]
struct Policy {
    menu: Value,
    state: Value,
}
impl Policy {
    fn read() -> Result<Self> {
        let menu = menu_all()?;
        let state = if menu["soundOutput"] == "external_arc" {
            luna("state", json!({}))?
        } else {
            Value::Null
        };
        Ok(Self { menu, state })
    }
}
struct RouteInfo {
    menu: Value,
    info: Value,
    records: Value,
    links: [u8; 4],
    route: Output,
    sink: usize,
}
impl RouteInfo {
    fn read(policy: &Policy) -> Result<Self> {
        let menu = policy.menu.clone();
        let links = levels()?;
        let state = &policy.state;
        let info = luna("info", json!({}))?;
        let route = output(state, &info, &menu, &links)?;
        transmitter(route.route, &text("/proc/lgtv-driver/audio/sndout")?)?;
        let sink = info["arcHDMIPort"]
            .as_u64()
            .filter(|p| (1..=4).contains(p))
            .ok_or("unknown return port")? as usize;
        Ok(Self {
            menu,
            info,
            records: controls()?,
            links,
            route,
            sink,
        })
    }
    fn plan(&self, port: usize, data: &[u8]) -> Result<Option<Action>> {
        change(
            &Inputs {
                menu: &self.menu,
                controls: &self.records,
                info: &self.info,
                links: self.links,
                route: &self.route,
            },
            port,
            self.sink,
            data,
            true,
        )
    }
}
// A failed automatic admission can leave already published offers behind.
// Never pulse the return link here. Only a foreground operation can do that.
fn withdrawal(ctx: &RouteInfo, port: usize, data: &[u8]) -> Result<Option<Action>> {
    if !(1..=4).contains(&port)
        || !(1..=4).contains(&ctx.sink)
        || ctx.links[port - 1] > 1
        || ctx.route.route == Route::Suspend
        || ctx.route.sink == Some(port)
        || (ctx.route.route != Route::Optical
            && (ctx.route.sink != Some(ctx.sink) || ctx.links[ctx.sink - 1] != 1))
    {
        return Ok(None);
    }
    make_change(
        &Inputs {
            menu: &ctx.menu,
            controls: &ctx.records,
            info: &ctx.info,
            links: ctx.links,
            route: &ctx.route,
        },
        port,
        ctx.sink,
        data,
        Offer::Stock,
    )
}

pub(in crate::device) fn withdraw_boot(allowed: impl Fn() -> bool) -> Result<()> {
    let guard = || {
        active()?;
        check(
            allowed() && model()? == "TrueHD" && owner()? == 0 && absent()?,
            "withdraw cancelled",
        )
    };
    let mut sent = [false; 4];
    for port in 1..=4 {
        guard()?;
        let plan = || withdrawal(&RouteInfo::read(&Policy::read()?)?, port, &image(port)?);
        let mut attempt = || -> Result<()> {
            let Some(a) = plan()? else { return Ok(()) };
            if a.builtin {
                return Err("built-in restore requires manager");
            }
            check(plan()?.as_ref() == Some(&a), "withdraw profile changed")?;
            guard()?;
            check(edid(port)? == a.edit.before, "withdraw image changed")?;
            syslog::detail("boot_withdraw", format_args!("port={port}"));
            publish_checked(&a, &mut sent[port - 1])
        };
        if let Err(e) = attempt() {
            syslog::reason("boot_withdraw_pending", e);
        }
    }
    guard()?;
    verify_restored()
}

fn write(a: &Action, id: u64, allowed: &impl Fn() -> bool, pulse: &mut bool) -> Result<()> {
    // Another source can negotiate while we repair a sibling. Re-read that
    // port and its route before every write. Never copy another port's EDID.
    let data = image(a.port)?;
    check(
        RouteInfo::read(&Policy::read()?)?
            .plan(a.port, &data)?
            .as_ref()
            == Some(a),
        "profile changed",
    )?;
    active()?;
    check(
        model()? == profile::TRIAL
            && owner()? == id
            && id != 0
            && edid(a.port)? == a.edit.before
            && allowed(),
        "repair cancelled",
    )?;
    publish_checked(a, pulse)
}
fn publish_checked(a: &Action, pulse: &mut bool) -> Result<()> {
    let hpd = reserve(pulse, a);
    let mut v = json!({"earc_audio":a.edit.target,"hpd_reset":hpd});
    if a.builtin {
        v["is_earc"] = json!(true);
    }
    syslog::detail(
        "profile_repair",
        format_args!(
            "port={} connected={} hpd={}",
            a.port,
            a.source_level,
            u8::from(hpd)
        ),
    );
    let reply = luna(
        "publish",
        json!({"id":format!("HDMI_{}",a.port),"values":v.to_string()}),
    );
    if edid(a.port)? == a.edit.after {
        return Ok(());
    }
    reply?;
    Err("profile readback pending")
}
// Charge the pulse before sending. A lost reply, a momentary good
// readback, a cable bounce or a regenerated profile cannot re-arm it.
fn reserve(sent: &mut bool, a: &Action) -> bool {
    a.source_level == 1 && !std::mem::replace(sent, true)
}

fn transmitter(route: Route, output: &str) -> Result<()> {
    use crate::device::audio::fields;
    let [arc] = fields(output, "[ARC]", ["ArcOnOff"])?;
    let [earc] = fields(output, "[EARC]", ["EArcOnOff"])?;
    check(
        match route {
            Route::Earc => arc == "0" && earc == "On",
            Route::Arc => arc == "1" && earc == "Off",
            Route::Optical => {
                arc == "0"
                    && earc == "Off"
                    && fields(output, "[OPTIC]", ["Open", "Connect", "Light"])? == ["1", "1", "1"]
            }
            Route::Suspend => false,
        },
        "output not ready",
    )
}

// Check active DTS at the transmitter as well. Quiet HDMI and the app
// screen do not need a playing stream to establish driver readiness.
fn confirm_output(route: Route) -> Result<()> {
    let input = Frame::input()?;
    let output = text("/proc/lgtv-driver/audio/sndout")?;
    transmitter(route, &output)?;
    if Frame::has_clock(&input) && matches!(input[2].as_str(), "DTS" | "DTS_HD") {
        match foreground()?.as_str() {
            "transition" => return Err("input changing"),
            "1" | "2" | "3" | "4" => verify_stream(route, &input[2], &output)?,
            _ => (),
        }
    }
    Ok(())
}
fn verify_stream(route: Route, codec: &str, output: &str) -> Result<()> {
    let section = if route == Route::Optical {
        "[OPTIC]"
    } else {
        "[ARC]"
    };
    check(
        route != Route::Suspend
            && (codec == "DTS" || (codec == "DTS_HD" && route == Route::Earc))
            && crate::device::audio::fields(
                output,
                section,
                ["Open", "Connect", "Mute", "OutputCodec"],
            )? == ["1", "1", "0", "Pass-Through"],
        "DTS output pending",
    )
}

#[derive(PartialEq)]
struct Proof {
    driver: u64,
    policy: Policy,
    images: Images,
    route: Output,
    links: [u8; 4],
    sink: usize,
}

#[derive(Default)]
pub(in crate::device) struct InputsCheck {
    clean: Option<Proof>,
    candidate: Option<Proof>,
    pulse: [bool; 4],
    awaiting_earc: bool,
}
impl InputsCheck {
    pub(in crate::device) fn invalidate(&mut self) {
        self.clean = None;
        self.candidate = None;
        // Keep both the pulse history and the interrupted route.
    }
    pub(in crate::device) fn repair(
        &mut self,
        images: &Images,
        id: u64,
        allowed: &impl Fn() -> bool,
        verify_driver: impl FnOnce() -> Result<()>,
    ) -> Result<bool> {
        self.review(
            images,
            id,
            Policy::read()?,
            RouteInfo::read,
            |a, p| write(a, id, allowed, p),
            |ctx, policy| {
                confirm_output(ctx.route.route)?;
                check(
                    Policy::read()? == *policy && levels()? == ctx.links,
                    "HDMI state changed",
                )?;
                active()?;
                check(model()? == profile::TRIAL && allowed(), "repair cancelled")?;
                verify_driver()
            },
        )
    }

    // Only a complete, unchanged verification can commit a fresh cache.
    // No "no action" result by itself constitutes proof of a healthy port.
    fn review(
        &mut self,
        images: &Images,
        id: u64,
        policy: Policy,
        read: impl FnOnce(&Policy) -> Result<RouteInfo>,
        mut apply: impl FnMut(&Action, &mut bool) -> Result<()>,
        confirm: impl FnOnce(&RouteInfo, &Policy) -> Result<()>,
    ) -> Result<bool> {
        if self
            .clean
            .as_ref()
            .is_some_and(|c| c.driver == id && c.policy == policy && &c.images == images)
        {
            return Ok(true);
        }
        self.clean = None;
        // Take the previous sample *before* fallible reads. Any interruption
        // requires a new pair, including when a previous repair was acknowledged.
        let previous = self.candidate.take();
        let context = read(&policy)?;
        let out = &context.route;
        check(
            id != 0
                && out.route != Route::Suspend
                && (1..=4).contains(&context.sink)
                && context.links.iter().all(|&l| l <= 1)
                && (out.route == Route::Optical
                    || (out.sink == Some(context.sink) && context.links[context.sink - 1] == 1)),
            "HDMI route pending",
        )?;
        // LG can briefly report ARC before completing an eARC handshake.
        // Explicit ARC selection or a change to Optical can retarget recovery.
        check(
            !(self.awaiting_earc
                && out.route == Route::Arc
                && policy.menu["eArcSupport"] == "on"
                && context.info["eARC"] == true),
            "eARC negotiation pending",
        )?;
        self.awaiting_earc = out.route == Route::Earc;
        if self.awaiting_earc {
            check(
                policy.state["advancedEarcCapability"]
                    .as_array()
                    .is_some_and(|rows| !rows.is_empty()),
                "receiver capabilities pending",
            )?;
        }
        let mut verified = true;
        for (i, data) in images.iter().enumerate() {
            let port = i + 1;
            let result = data.as_ref().map_err(|e| *e).and_then(|b| {
                if out.sink == Some(port) {
                    // The active receiver is read and validated, never driven
                    // as a source by this background worker.
                    check(
                        matches!(
                            edid::advertised(port, b)?,
                            edid::Advertised::NoDts
                                | edid::Advertised::Core
                                | edid::Advertised::CoreAndHd
                                | edid::Advertised::LimitedHd
                        ),
                        "unrecognized return profile",
                    )?;
                    return Ok(None);
                }
                let mode = policy.menu[format!("inputAudioFormatHDMI{port}")]
                    .as_str()
                    .ok_or("missing input policy")?;
                desired(out, mode, true).ok_or("unknown input policy")?;
                context.plan(port, b)
            });
            let issue = match result {
                Ok(None) => continue,
                Ok(Some(a)) => apply(&a, &mut self.pulse[i]).err(),
                Err(e) => Some(e),
            };
            verified = false;
            if let Some(e) = issue {
                syslog::detail(
                    "profile_wait",
                    format_args!("port={port} reason={}", syslog::reason_text(e)),
                );
            }
        }
        if !verified {
            return Ok(false);
        }
        confirm(&context, &policy)?;
        let snapshot = Proof {
            driver: id,
            policy,
            images: images.clone(),
            route: context.route,
            links: context.links,
            sink: context.sink,
        };
        if previous.as_ref() != Some(&snapshot) {
            self.candidate = Some(snapshot);
            return Ok(false);
        }
        self.clean = Some(snapshot);
        self.pulse = [false; 4];
        Ok(true)
    }
}
#[cfg(test)]
mod tests;
