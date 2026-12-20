//! Special case for a stale profile on the port carrying eARC. The manager
//! owns the request, the install lock and the activation lock. No background
//! launch or automatic enable can select an output or reset this port.
use super::*;

pub(super) const PENDING: &str = "eARC restoration pending";

#[derive(Debug, PartialEq, Eq, serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Goal {
    port: usize,
    before: String,
    after: String,
    receiver: String,
}

impl Goal {
    fn parse(bytes: &[u8]) -> Result<Self> {
        let g: Self = serde_json::from_slice(bytes).map_err(|_| PENDING)?;
        check(
            (1..=4).contains(&g.port)
                && g.before != g.after
                && [&g.before, &g.after, &g.receiver]
                    .iter()
                    .all(|s| s.len() == 64 && s.bytes().all(|b| b.is_ascii_hexdigit())),
            PENDING,
        )?;
        Ok(g)
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum Phase {
    Negotiating,
    Speaker,
    Connected(String),
    Changed,
}

// Only a previously confirmed HDMI eARC route is eligible. Never infer the
// previous setting from the current port number or from cached SADs.
fn phase(
    port: usize,
    menu: &Value,
    state: &Value,
    info: &Value,
    links: &[u8; 4],
    transmitter: bool,
) -> Result<Phase> {
    if info["arcHDMIPort"] != port
        || menu["soundOutputDigital"] != "passThrough"
        || menu["eArcSupport"] != "on"
        || menu[format!("inputAudioFormatHDMI{port}")] != "bitstream"
        || !matches!(
            menu["soundOutput"].as_str(),
            Some("external_arc" | "tv_speaker")
        )
    {
        return Ok(Phase::Changed);
    }
    if links[port - 1] != 1 || info["eARC"] != true {
        return Ok(Phase::Negotiating);
    }
    if menu["soundOutput"] == "tv_speaker"
        && state["audioDeviceType"] == "none"
        && state["arcActivation"] == "None"
    {
        return Ok(Phase::Speaker);
    }
    let route = output(state, info, menu, links)?;
    if !qualified(&route) || !transmitter {
        return Ok(Phase::Negotiating);
    }
    // output() validated each fixed-width SAD. Ignore row ordering.
    let mut rows = state["advancedEarcCapability"]
        .as_array()
        .ok_or(PENDING)?
        .iter()
        .map(|r| {
            r["hexSAD"]
                .as_str()
                .unwrap_or_default()
                .to_ascii_lowercase()
        })
        .collect::<Vec<_>>();
    rows.sort_unstable();
    Ok(Phase::Connected(sha(rows.concat().as_bytes())))
}

fn observe(port: usize) -> Result<Phase> {
    context(false)?;
    let menu = menu_all()?;
    let state = luna("state", json!({}))?;
    let info = luna("info", json!({}))?;
    let [tx] = crate::device::audio::fields(
        &text("/proc/lgtv-driver/audio/sndout")?,
        "[EARC]",
        ["EArcOnOff"],
    )?;
    let sample = phase(port, &menu, &state, &info, &levels()?, tx == "On")?;
    check(menu_all()? == menu, PENDING)?;
    context(false)?;
    Ok(sample)
}

#[derive(Default)]
struct Recovery {
    stable: Tracker<Phase>,
    requested: bool,
}

#[derive(PartialEq, Eq, Debug)]
enum Step {
    Wait,
    Reconnect,
    Verify,
}

impl Recovery {
    fn next(&mut self, at: u64, sample: Result<Phase>, receiver: &str) -> Result<Step> {
        let Ok(p) = sample else {
            self.stable.invalidate();
            return Ok(Step::Wait);
        };
        if p == Phase::Changed {
            return Err(PENDING);
        }
        if !self.stable.see(at, p.clone()) {
            return Ok(Step::Wait);
        }
        match p {
            Phase::Connected(id) => {
                check(id == receiver, PENDING)?;
                Ok(Step::Verify)
            }
            Phase::Speaker if !self.requested => {
                self.requested = true;
                self.stable.invalidate();
                Ok(Step::Reconnect)
            }
            _ => Ok(Step::Wait),
        }
    }
}

fn settle(g: &Goal) -> Result<()> {
    let end = now() + 11_000_000;
    let mut recovery = Recovery::default();
    while now() < end {
        let sample = observe(g.port);
        match recovery.next(now(), sample, &g.receiver)? {
            Step::Wait => (),
            Step::Reconnect => {
                // The setting reply can be lost. Send at most one command and
                // require fresh proof of the link even on a successful reply.
                let _ = crate::device::launcher::app::reconnect_return(|| {
                    check(observe(g.port)? == Phase::Speaker, PENDING)?;
                    let digest = edid(g.port)?;
                    check(digest == g.after || digest == g.before, PENDING)?;
                    context(false)
                });
            }
            Step::Verify => return Ok(()),
        }
        sleep(180);
    }
    Err(PENDING)
}

fn finish(lock: &Locked, bytes: &[u8], g: &Goal, mut targets: Targets) -> Result<()> {
    targets[g.port - 1] = Some(g.after.clone());
    confirm_originals(&targets)?;
    check(
        observe(g.port)? == Phase::Connected(g.receiver.clone()),
        PENDING,
    )?;
    lock.finish_return(bytes).map_err(|_| PENDING)
}

// A fresh user retry may re-plan only the exact return preimage. Check the
// remaining sources again: LG can republish one while eARC reconnects.
pub(super) fn resume(bytes: &[u8], targets: &mut Targets) -> Result<()> {
    let g = Goal::parse(bytes)?;
    settle(&g).map_err(|_| PENDING)?;
    let image = edid(g.port)?;
    if image != g.before {
        check(image == g.after, "HDMI restoration pending")?;
        targets[g.port - 1] = Some(g.after);
    }
    Ok(())
}

pub(super) fn complete(lock: &Locked, targets: Targets) -> Result<()> {
    match lock.return_check().map_err(|_| PENDING)? {
        None => confirm_originals(&targets),
        Some(bytes) => finish(lock, &bytes, &Goal::parse(&bytes)?, targets),
    }
}

pub(super) fn restore(lock: &Locked, a: &Action, targets: Targets) -> Result<()> {
    check(a.port == a.sink, PENDING)?;
    let Phase::Connected(receiver) = observe(a.port)? else {
        return Err(PENDING);
    };
    let g = Goal {
        port: a.port,
        before: a.edit.before.clone(),
        after: a.edit.after.clone(),
        receiver,
    };
    let bytes = if let Some(bytes) = lock.return_check().map_err(|_| PENDING)? {
        check(Goal::parse(&bytes)? == g, PENDING)?;
        bytes
    } else {
        let bytes = serde_json::to_vec(&g).map_err(|_| PENDING)?;
        lock.begin_return(&bytes).map_err(|_| PENDING)?;
        bytes
    };
    check(
        observe(g.port)? == Phase::Connected(g.receiver.clone())
            && edid(g.port)? == g.before
            && cable(driver_index(g.port)?)? == 1,
        PENDING,
    )?;
    context(false)?;
    // Even if the reply or EDID readback failed, recover the selected
    // sound route. The complete readback below decides success.
    let _ = send_profile(a, false);
    settle(&g).map_err(|_| PENDING)?;
    finish(lock, &bytes, &g, targets)
}

#[cfg(test)]
mod tests;
