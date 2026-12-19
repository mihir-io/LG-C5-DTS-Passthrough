//! Only explicit application transitions call this code, with the activation
//! lock held and the module absent. Never pulse the return channel, switch
//! outputs, edit a persistent EDID table or restart an HDMI service.
use super::*;

#[derive(Clone, Debug, PartialEq, Eq)]
struct Action {
    port: usize,
    sink: usize,
    edit: Edit,
}

fn qualified(out: &Output) -> bool {
    out.route == Route::Earc
        && out.confirmed
        && out.hd
        && out.core
        && out.receiver.measured_pair
        && out.sink.is_some()
}

fn plan(inputs: &Inputs<'_>, port: usize, data: &[u8], enable: bool) -> Result<Option<Action>> {
    let Some(sink) = inputs.route.sink else {
        return Ok(None);
    };
    if !qualified(inputs.route)
        || !(1..=4).contains(&port)
        || port == sink
        || inputs.links[port - 1] != 1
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
    let r = row(&inputs.controls["data"], "inputPort", port)?;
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
    Ok(Some(Action { port, sink, edit }))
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
    let mut changes = Vec::new();
    if qualified(&route) {
        for port in 1..=4 {
            if Some(port) == route.sink || links[port - 1] == 0 {
                continue;
            }
            let data = edid_bytes(&text(&format!(
                "/proc/lg/hdmi20/port{}/edid",
                driver_index(port)?
            ))?)?;
            if let Some(a) = plan(&inputs, port, &data, enable)? {
                changes.push(a);
            }
        }
    }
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

fn publish(a: &Action, enable: bool) -> Result<()> {
    context(enable)?;
    check(
        link_pair(a.port, a.sink)? == [1, 1] && edid(a.port)? == a.edit.before,
        "HDMI refresh preimage changed",
    )?;
    let values = json!({"earc_audio":a.edit.target,"hpd_reset":true}).to_string();
    let result = luna(
        "publish",
        json!({"id":format!("HDMI_{}",a.port),"values":values}),
    );
    // A delayed reply can hide a successful write. Read back the complete
    // image and never send a second pulse to compensate for a lost reply.
    let end = now() + 3_000_000;
    loop {
        let digest = edid(a.port)?;
        if digest == a.edit.after {
            return context(enable);
        }
        check(digest == a.edit.before, "unexpected HDMI readback")?;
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

fn verify_offers(
    expected: &Targets,
    mut read: impl FnMut(usize) -> Result<Vec<u8>>,
) -> Result<[String; 4]> {
    let mut hashes = [const { String::new() }; 4];
    for (index, target) in expected.iter().enumerate() {
        let port = index + 1;
        let data = read(port)?;
        let digest = sha(&data);
        check(
            edid::advertised(port, &data)? == edid::Advertised::NoDts
                && target.as_ref().is_none_or(|wanted| wanted == &digest),
            "HDMI restoration pending",
        )?;
        hashes[index] = digest;
    }
    Ok(hashes)
}

fn confirm_originals(expected: &Targets) -> Result<()> {
    let hashes = verify_offers(expected, |port| {
        edid_bytes(&text(&format!(
            "/proc/lg/hdmi20/port{}/edid",
            driver_index(port)?
        ))?)
    })?;
    check(
        model()? == "TrueHD" && owner()? == 0 && absent()? && ports()? == hashes,
        "HDMI restoration pending",
    )
}

pub(in crate::device) fn verify_restored() -> Result<()> {
    confirm_originals(&[const { None }; 4])
}

pub(in crate::device) fn refresh_installed(enable: bool) -> Result<()> {
    // Restoring configd is distinct from repairing an already published
    // offer. A background stop can verify a clean TV, never pulse a source.
    let mut completed: Targets = [const { None }; 4];
    if !enable {
        if confirm_originals(&completed).is_ok() {
            return Ok(());
        }
        check(foreground()? == "manager", "HDMI restoration pending")?;
    }
    let mut stable = Tracker::default();
    let deadline = now() + 13_000_000;
    while now() < deadline {
        let p = read_plan(enable)?;
        if !stable.see(now(), p.clone()) {
            sleep(240);
            continue;
        }
        let Some(a) = p.changes.first() else {
            return if enable {
                Ok(())
            } else {
                confirm_originals(&completed)
            };
        };
        check(
            completed[a.port - 1].is_none(),
            "HDMI reverted after refresh",
        )?;
        publish(a, enable)?;
        completed[a.port - 1] = Some(a.edit.after.clone());
        stable = Tracker::default();
    }
    Err("HDMI refresh did not settle")
}

#[cfg(test)]
mod tests;
