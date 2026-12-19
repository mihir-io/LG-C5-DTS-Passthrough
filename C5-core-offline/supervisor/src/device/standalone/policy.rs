//! Read-only policy shared by the C5 observer and workstation replay.
//! No activation, parameter writes, driver calls or service refreshes.
use super::*;
use edid::Advertised;
use serde::Serialize;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Limit {
    Off,
    Core,
    CoreAndHd,
}

fn ceiling(o: &Output) -> Limit {
    match o.route {
        Route::Suspend => Limit::Off,
        Route::Arc | Route::Optical => Limit::Core,
        Route::Earc if !o.core || !o.confirmed => Limit::Off,
        Route::Earc if o.hd => Limit::CoreAndHd,
        Route::Earc => Limit::Core,
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum Profile {
    ReturnChannel,
    Disconnected,
    Unreadable,
    NoDts,
    HdOnCoreRoute,
    DtsWhileUnavailable,
    Inactive,
    AwaitSelection,
    AwaitLg,
    Mismatch,
    Matches,
}

// Read actual offers independently of LG's control/template records. Surface
// excessively broad offers on the first sample, even during renegotiation.
fn profile_for(v: &View, p: &Port, limit: Limit) -> Profile {
    if Some(p.number) == v.output.sink {
        return Profile::ReturnChannel;
    }
    if !p.present {
        return Profile::Disconnected;
    }
    let ad = p.advertised;
    if ad == Advertised::Unknown {
        return Profile::Unreadable;
    }
    if v.model == "TrueHD" && ad == Advertised::NoDts {
        return Profile::NoDts;
    }
    if limit == Limit::Core
        && matches!(
            ad,
            Advertised::CoreAndHd | Advertised::OtherHd | Advertised::LimitedHd
        )
    {
        return Profile::HdOnCoreRoute;
    }
    if limit == Limit::Off || p.role == "pcm_or_unknown" {
        return if ad == Advertised::NoDts {
            Profile::Inactive
        } else {
            Profile::DtsWhileUnavailable
        };
    }
    if ad != Advertised::NoDts && (v.driver == 0 || v.model != profile::TRIAL) {
        return Profile::DtsWhileUnavailable;
    }
    if p.role == "already_published"
        && p.edit
            .as_ref()
            .is_some_and(|e| e.unchanged() && e.before == p.digest)
        && matches!(
            (limit, ad),
            (Limit::Core, Advertised::Core)
                | (
                    Limit::CoreAndHd,
                    Advertised::CoreAndHd | Advertised::LimitedHd
                )
        )
    {
        return Profile::Matches;
    }
    if p.role == "awaiting_selection" {
        if v.front == p.number.to_string() {
            Profile::AwaitLg
        } else {
            Profile::AwaitSelection
        }
    } else {
        Profile::Mismatch
    }
}

#[derive(Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
enum State {
    Settling,
    Suspended,
    WaitingForInput,
    InactiveInput,
    NoSinkCapability,
    UnconfirmedSink,
    UnknownModel,
    Stock,
    DriverWithStockModel,
    UnexpectedOffer,
    DriverAbsent,
    WaitingForProfile,
    WaitingForTransport,
    TransportPresent,
}

#[derive(Debug, PartialEq, Eq, Serialize)]
struct Assessment {
    state: State,
    selected: Option<usize>,
    limit: Limit,
    inputs: Vec<Profile>,
}

// A matching EDID and a clock are evidence of a transport only. They
// cannot certify an encoded callback or authorize a driver to stay loaded.
fn assess(v: &View, stable: bool) -> Assessment {
    let limit = ceiling(&v.output);
    let inputs: Vec<_> = v.ports.iter().map(|p| profile_for(v, p, limit)).collect();
    let selected = v
        .front
        .parse::<usize>()
        .ok()
        .filter(|n| (1..=4).contains(n));
    let port = selected.and_then(|n| v.ports.iter().position(|p| p.number == n));
    let current = port.map(|idx| inputs[idx]);
    let state = if !stable {
        State::Settling
    } else if v.output.route == Route::Suspend {
        State::Suspended
    } else if matches!(
        current,
        None | Some(Profile::Disconnected | Profile::ReturnChannel)
    ) {
        State::WaitingForInput
    } else if port.is_some_and(|i| v.ports[i].role == "pcm_or_unknown") {
        State::InactiveInput
    } else if v.model == "TrueHD" {
        match current {
            Some(Profile::NoDts) if v.driver != 0 => State::DriverWithStockModel,
            Some(Profile::NoDts) => State::Stock,
            Some(Profile::Unreadable) => State::WaitingForProfile,
            _ => State::UnexpectedOffer,
        }
    } else if v.model != profile::TRIAL {
        State::UnknownModel
    } else if v.driver == 0 {
        State::DriverAbsent
    } else if limit == Limit::Off {
        State::NoSinkCapability
    } else if !v.output.confirmed {
        State::UnconfirmedSink
    } else if current != Some(Profile::Matches) {
        State::WaitingForProfile
    } else if !v.transport {
        State::WaitingForTransport
    } else {
        State::TransportPresent
    };
    Assessment {
        state,
        selected,
        limit,
        inputs,
    }
}

pub(super) fn sample(tracker: &mut Tracker<View>, at: u64, view: &View) -> Value {
    let stable = tracker.see(at, view.clone());
    json!({"epoch":tracker.epoch,"stable":stable,"view":view,"assessment":assess(view,stable)})
}

// Replay raw observations, never a caller's interpretation of a profile,
// eligibility bit, stability decision or instruction to change the TV.
#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Capture {
    front: String,
    model: String,
    driver: u64,
    transport: bool,
    levels: [u8; 4],
    menu: Value,
    state: Value,
    info: Value,
    controls: Value,
    services: u64,
    ports: [String; 4],
}

impl Capture {
    fn view(self) -> Result<View> {
        check(
            matches!(
                self.front.as_str(),
                "1" | "2" | "3" | "4" | "home" | "other" | "transition"
            ) && self.levels.iter().all(|&n| n <= 1)
                && self.model.len() <= 64
                && ["soundOutput", "soundOutputDigital", "eArcSupport"]
                    .iter()
                    .all(|k| self.menu[*k].is_string()),
            "invalid route observation",
        )?;
        let output = output(&self.state, &self.info, &self.menu, &self.levels)?;
        let inputs = Inputs {
            menu: &self.menu,
            controls: &self.controls,
            info: &self.info,
            links: self.levels,
            route: &output,
        };
        let mut ports = Vec::with_capacity(4);
        for (i, hex) in self.ports.iter().enumerate() {
            check(matches!(hex.len(), 512 | 1024), "invalid route EDID size")?;
            ports.push(inputs.inspect(i + 1, &decode(hex)?));
        }
        let generation = inputs.generation(&self.state, &json!(self.services));
        Ok(View {
            front: self.front,
            output,
            ports,
            model: self.model,
            driver: self.driver,
            transport: self.transport,
            generation,
        })
    }
}

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Record {
    at_us: u64,
    sample: Option<Capture>,
}

fn step(tracker: &mut Tracker<View>, record: Record) -> Result<Value> {
    match record.sample {
        None => {
            let delay = tracker.invalidate();
            Ok(json!({"waiting":"missing observation","retry_ms":delay}))
        }
        Some(c) => Ok(sample(tracker, record.at_us, &c.view()?)),
    }
}

pub(in crate::device) fn replay() -> Result<()> {
    use std::io::{BufRead, Read};
    let mut input = std::io::stdin().lock();
    let mut tracker = Tracker::default();
    let mut line = Vec::new();
    let mut started = false;
    loop {
        line.clear();
        let n = input
            .by_ref()
            .take(65_537)
            .read_until(b'\n', &mut line)
            .map_err(|_| "route replay input")?;
        if n == 0 {
            return check(started, "empty route replay");
        }
        check(n <= 65536, "route replay line too long")?;
        let r = serde_json::from_slice(&line).map_err(|_| "invalid route record")?;
        report(&step(&mut tracker, r)?)?;
        started = true;
    }
}

#[cfg(test)]
mod tests;
