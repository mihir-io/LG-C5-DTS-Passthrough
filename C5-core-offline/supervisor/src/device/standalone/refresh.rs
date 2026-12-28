//! Manual Enable and Disable refresh all four inputs in the foreground.
//! A separate path reconciles legacy receipts and incomplete restores.
use super::*;
use crate::device::launcher::{syslog, Locked};
mod inputs;
mod switch;
pub(in crate::device) use switch::switch_all;
mod return_audio;
pub(in crate::device) use inputs::{read_inputs, withdraw_boot, InputsCheck};

#[derive(Clone, Debug, PartialEq, Eq)]
struct Action {
    port: usize,
    sink: usize,
    source_level: u8,
    edit: Edit,
    builtin: bool,
    optical: bool,
}

fn qualified(out: &Output) -> bool {
    out.route == Route::Earc
        && out.confirmed
        && out.hd
        && out.core
        && out.receiver.measured_pair
        && out.sink.is_some()
}

// A low 5 V line means no powered source, not an empty EDID. Only the
// foreground manager can withdraw a known offer on such a socket. The
// normal per-image and control-record checks still apply.
fn eligible(inputs: &Inputs<'_>, port: usize, enable: bool) -> bool {
    if !(1..=4).contains(&port) || (enable && inputs.route.sink == Some(port)) {
        return false;
    }
    match inputs.links[port - 1] {
        1 => true,
        0 => {
            !enable
                && (qualified(inputs.route)
                    || matches!(inputs.route.route, Route::Arc | Route::Optical))
                && inputs.route.sink != Some(port)
                && inputs.menu[format!("inputAudioFormatHDMI{port}")] == "bitstream"
        }
        _ => false,
    }
}

fn plan(inputs: &Inputs<'_>, port: usize, data: &[u8], enable: bool) -> Result<Option<Action>> {
    let Some(sink) = inputs.route.sink else {
        return Ok(None);
    };
    if !qualified(inputs.route)
        || !eligible(inputs, port, enable)
        || inputs.menu[format!("inputAudioFormatHDMI{port}")] != "bitstream"
    {
        return Ok(None);
    }
    let ad = edid::advertised(port, data)?;
    if !matches!(
        (enable, ad),
        (true, edid::Advertised::NoDts) | (false, edid::Advertised::CoreAndHd)
    ) {
        return Ok(None);
    }
    // A normal LG-generated offer needs no intervention. Only dynamic
    // inputs in both control planes support this particular EIM operation.
    let r = inputs::control(inputs, port)?;
    let t = row(&inputs.info["edidInfo"], "port", port)?;
    if r["ctrlType"] != 2 || t["dynamicEdid"] != true {
        return Ok(None);
    }
    let (from, to) = if enable {
        (Offer::Stock, Offer::Hd)
    } else {
        (Offer::Hd, Offer::Stock)
    };
    let (edit, next) = edid::build(port, data, to)?;
    let stock = if enable { &edit.original } else { &edit.target };
    let known = |s: &Value| s == &edit.original || s == &edit.target;
    check(
        !edit.unchanged()
            && matches!(
                stock.as_str(),
                profile::EARLY | "2c0f7f07150750570600670400"
            )
            && r["inputType"] == "hdmi"
            && edit.speaker == "835f0000"
            && r["sadb"] == edit.speaker
            && t["SADB"] == edit.speaker
            && known(&r["sads"])
            && known(&t["SADs"])
            && edid::build(port, &next, from)?.1 == data,
        "unverified HDMI audio profile",
    )?;
    Ok(Some(Action {
        port,
        sink,
        source_level: inputs.links[port - 1],
        edit,
        builtin: false,
        optical: false,
    }))
}

#[derive(Clone, PartialEq, Eq)]
struct Plan {
    generation: String,
    changes: Vec<Action>,
}

fn context(enable: bool) -> Result<()> {
    let expected = if enable { profile::TRIAL } else { "TrueHD" };
    check(
        foreground()? == "manager" && owner()? == 0 && absent()? && model()? == expected,
        "HDMI refresh context changed",
    )
}

fn read_plan(enable: bool) -> Result<Plan> {
    let start = now();
    context(enable)?;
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
    let changes = plan_inputs(&inputs, enable, image)?;
    let generation = inputs.generation(&state, &services()?);
    context(enable)?;
    check(
        links == levels()? && menu == menu_all()? && now() - start < 4_000_000,
        "HDMI refresh changed",
    )?;
    Ok(Plan {
        generation,
        changes,
    })
}

fn plan_inputs(
    inputs: &Inputs<'_>,
    enable: bool,
    mut read: impl FnMut(usize) -> Result<Vec<u8>>,
) -> Result<Vec<Action>> {
    let mut changes = Vec::new();
    if inputs.route.route == Route::Suspend || (enable && !qualified(inputs.route)) {
        return Ok(changes);
    }
    for port in 1..=4 {
        if !eligible(inputs, port, enable) {
            continue;
        }
        let data = read(port)?;
        if !enable {
            if let Some(a) = inputs::withdraw(inputs, port, &data)? {
                changes.push(a);
                continue;
            }
        }
        if let Some(a) = plan(inputs, port, &data, enable)? {
            changes.push(a);
        }
    }
    changes.sort_by_key(|a| a.port == a.sink);
    Ok(changes)
}

fn same_source(a: &Action, enable: bool, live: [u8; 2]) -> bool {
    a.port != a.sink
        && live == [a.source_level, 1]
        && (a.source_level == 1 || (a.source_level == 0 && !enable && !a.builtin))
}

fn publish(a: &Action, enable: bool) -> Result<()> {
    context(enable)?;
    if a.source_level == 0 {
        inputs::active()?;
    }
    check(
        (if a.optical {
            !enable
                && cable(driver_index(a.port)?)? == a.source_level
                && menu_all()?["soundOutput"] == "external_optical"
        } else {
            same_source(a, enable, link_pair(a.port, a.sink)?)
        }) && edid(a.port)? == a.edit.before,
        "HDMI refresh preimage changed",
    )?;
    send_profile(a, enable)?;
    if a.source_level == 0 {
        inputs::active()?;
        check(
            if a.optical {
                menu_all()?["soundOutput"] == "external_optical"
                    && cable(driver_index(a.port)?)? == 0
            } else {
                same_source(a, enable, link_pair(a.port, a.sink)?)
            },
            "HDMI connection changed during restore",
        )?;
    }
    Ok(())
}

fn send_profile(a: &Action, enable: bool) -> Result<()> {
    let values = if a.builtin {
        if enable && a.edit.target == "2c095707150750570701670407" {
            json!({"is_earc":true,"earc_audio":a.edit.target,"hpd_reset":true})
        } else {
            // Re-select LG's built-in profile for the saved model. Do not
            // import the cached receiver speaker map onto an inactive port.
            check(
                !enable || a.edit.target == "320957071507505707013d1ec05f7e07670407",
                "unexpected built-in target",
            )?;
            json!({"is_earc":false,"hpd_reset":true})
        }
    } else {
        json!({"earc_audio":a.edit.target,"hpd_reset":true})
    }
    .to_string();
    syslog::detail(
        "profile_request",
        format_args!(
            "port={} sink={} enable={} before={:.12} target={:.12}",
            a.port,
            a.sink,
            u8::from(enable),
            a.edit.before,
            a.edit.after
        ),
    );
    let result = luna(
        "publish",
        json!({"id":format!("HDMI_{}",a.port),"values":values}),
    );
    // A delayed reply can hide a successful write. Read back the complete
    // image and never send a second pulse to compensate for a lost reply.
    let end = now() + 3_000_000;
    loop {
        // A hotplug can briefly make the extension blocks unreadable.
        // Only the exact proposed image is proof that the request landed.
        let current = edid(a.port);
        let seen = current.as_deref().unwrap_or("unreadable");
        syslog::detail(
            "profile_readback",
            format_args!(
                "port={} reply={} seen={:.12} target={:.12}",
                a.port,
                u8::from(result.is_ok()),
                seen,
                a.edit.after
            ),
        );
        if seen == a.edit.after {
            // An unchanged digest cannot prove an explicit HPD request succeeded.
            if a.edit.unchanged() {
                result?;
            }
            return context(enable);
        }
        if enable && current.is_ok() && seen != a.edit.before {
            return Err("unexpected HDMI readback");
        }
        if now() >= end {
            return result.and(Err("HDMI refresh not confirmed"));
        }
        sleep(90);
    }
}

// Eligibility to pulse an input is deliberately narrower than the set
// we must inspect. Include the return port and disconnected inputs here,
// even when the HDMI services report an empty change list.
type Targets = [Option<String>; 4];

fn image(port: usize) -> Result<Vec<u8>> {
    edid_bytes(&text(&format!(
        "/proc/lg/hdmi20/port{}/edid",
        driver_index(port)?
    ))?)
}

fn stock_digest(port: usize, data: &[u8], target: &Option<String>) -> Result<String> {
    let digest = sha(data);
    check(
        edid::advertised(port, data)? == edid::Advertised::NoDts
            && target.as_ref().is_none_or(|wanted| wanted == &digest),
        "HDMI restoration pending",
    )?;
    Ok(digest)
}

fn verify_offers(
    expected: &Targets,
    mut read: impl FnMut(usize) -> Result<Vec<u8>>,
) -> Result<[String; 4]> {
    let mut hashes = [const { String::new() }; 4];
    for (index, target) in expected.iter().enumerate() {
        let port = index + 1;
        let data = read(port)?;
        hashes[index] = stock_digest(port, &data, target).inspect_err(|e| {
            syslog::detail(
                "restore_port",
                format_args!(
                    "port={port} seen={:.12} expected={:.12}",
                    sha(&data),
                    target.as_deref().unwrap_or("stock")
                ),
            );
            syslog::reason("restore_wait", e);
        })?;
    }
    Ok(hashes)
}

fn confirm_originals(expected: &Targets) -> Result<()> {
    let hashes = verify_offers(expected, image)?;
    check(
        model()? == "TrueHD" && owner()? == 0 && absent()? && ports()? == hashes,
        "HDMI restoration pending",
    )
}

pub(in crate::device) fn verify_restored() -> Result<()> {
    confirm_originals(&[const { None }; 4])
}

pub(in crate::device) fn restore_installed(lock: &Locked) -> Result<()> {
    refresh_installed(Some(lock))
}

// A source may republish an old offer while another input reconnects.
// A second pulse requires a previously *verified* write, the same exact
// stale image, matching route and a fresh stable plan. A missing reply
// alone never permits a retry. The return port uses its own receipt.
#[derive(Default)]
struct Writes([Option<(Action, bool)>; 4]);
impl Writes {
    fn allow(&self, a: &Action, enable: bool) -> bool {
        match &self.0[a.port - 1] {
            None => true,
            Some((prior, repeated)) => !enable && !*repeated && a.port != a.sink && prior == a,
        }
    }
    fn verified(&mut self, a: &Action) {
        let slot = &mut self.0[a.port - 1];
        *slot = Some((a.clone(), slot.is_some()));
    }
}

fn refresh_installed(restore: Option<&Locked>) -> Result<()> {
    let enable = restore.is_none();
    // Restoring configd is distinct from repairing an already published
    // offer. A background stop can verify a clean TV, never pulse a source.
    let mut completed: Targets = [const { None }; 4];
    if let Some(lock) = restore {
        if let Some(bytes) = lock.return_check().map_err(|_| return_audio::PENDING)? {
            return_audio::resume(&bytes, &mut completed)?;
        } else if confirm_originals(&completed).is_ok() {
            return Ok(());
        }
        check(foreground()? == "manager", "HDMI restoration pending")?;
    }
    let mut stable = Tracker::default();
    let mut writes = Writes::default();
    let deadline = now() + 13_000_000;
    while now() < deadline {
        let p = match read_plan(enable) {
            Ok(p) => p,
            Err(e) if !enable => {
                // Drop all evidence across a failed or inconsistent read.
                // A changed owner, menu foreground or model stops the job.
                context(false)?;
                syslog::reason("restore_plan_wait", e);
                stable = Tracker::default();
                sleep(240);
                continue;
            }
            Err(e) => return Err(e),
        };
        if !stable.see(now(), p.clone()) {
            sleep(240);
            continue;
        }
        let Some(a) = p.changes.first() else {
            let Some(lock) = restore else { return Ok(()) };
            // The manager's control records can go clean before the actual
            // EDIDs. Re-sample the hardware and re-plan the remaining ports.
            match return_audio::complete(lock, completed.clone()) {
                Err("HDMI restoration pending") => {
                    context(false)?;
                    stable = Tracker::default();
                    sleep(240);
                    continue;
                }
                result => return result,
            }
        };
        if a.port == a.sink && !a.optical {
            let lock = restore.ok_or("return port during enable")?;
            check(completed[a.port - 1].is_none(), "return port reverted")?;
            for (idx, target) in completed.iter().enumerate() {
                if idx + 1 != a.port {
                    stock_digest(idx + 1, &image(idx + 1)?, target)?;
                }
            }
            return return_audio::restore(lock, a, completed);
        }
        check(writes.allow(a, enable), "HDMI reverted after refresh")?;
        match publish(a, enable) {
            Ok(()) => {
                writes.verified(a);
                completed[a.port - 1] = Some(a.edit.after.clone());
            }
            Err("HDMI refresh preimage changed") if !enable => {
                // Nothing was sent. A new plan must pass the full guard.
                syslog::reason("restore_wait", "source changed before publish");
            }
            Err(e) => return Err(e),
        }
        stable = Tracker::default();
    }
    if let Some(lock) = restore {
        context(false)?;
        return return_audio::complete(lock, completed);
    }
    Err("HDMI refresh did not settle")
}

#[cfg(test)]
mod tests;
