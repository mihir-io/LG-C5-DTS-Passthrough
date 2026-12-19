//! Simulate an HDMI profile generation before its first publication. Input is
//! a pending proposal, never a live EDID to repair. No service or driver I/O.
use super::*;
use edid::Advertised;
use serde::Deserialize;

#[derive(Clone, Copy, Debug, Deserialize, PartialEq)]
enum Hardware {
    #[serde(rename = "c5_33_31_69")]
    C5,
    #[serde(rename = "native_dts")]
    Native,
    #[serde(other)]
    Unknown,
}

// Optical has no receiver exchange. Direct ARC can omit DTS even on a
// verified receiver. Only a recording of independent confirmation for
// this connection can fill that gap, never an old eARC capability list.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Confirmation {
    route: Route,
    connection: u64,
    services: u64,
}

#[derive(Clone, Debug, Deserialize, PartialEq)]
#[serde(deny_unknown_fields)]
struct Context {
    connection: u64,
    services: u64,
    driver: u64,
    model: String,
    levels: [u8; 4],
    menu: Value,
    state: Value,
    info: Value,
    control: Value,
    core_for: Option<Confirmation>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Request {
    profile: Hardware,
    port: usize,
    stock: String,
    proposed: String,
    before: Context,
    after: Context,
}

impl Context {
    fn choose(&self, port: usize, out: &Output) -> (Offer, &'static str) {
        if self.driver == 0 || self.model != profile::TRIAL {
            return (Offer::Stock, "inactive");
        }
        if self.menu[format!("inputAudioFormatHDMI{port}")] != "bitstream" {
            return (Offer::Stock, "input_not_bitstream");
        }
        let verified = self.core_for
            == Some(Confirmation {
                route: out.route,
                connection: self.connection,
                services: self.services,
            });
        match out.route {
            Route::Suspend => (Offer::Stock, "output_unavailable"),
            Route::Arc | Route::Optical if verified => (Offer::Core, "confirmed_core"),
            // The ARC experiment can encounter a stale eARC capability
            // record. Never promote a previous eARC observation here.
            Route::Arc | Route::Optical => (Offer::Stock, "needs_core_confirmation"),
            Route::Earc if !out.confirmed => (Offer::Stock, "no_compatible_core"),
            Route::Earc => match out.receiver.ma_rates {
                Some(rates) => (Offer::LimitedHd(rates), "receiver_ma"),
                None => (Offer::Core, "receiver_core"),
            },
        }
    }

    fn path(&self, port: usize, stock: &Edit, proposed: &Edit) -> Result<&'static str> {
        let ctrl = &self.control;
        check(
            ctrl["inputType"] == "hdmi" && ctrl["inputPort"] == port,
            "wrong control input",
        )?;
        match ctrl["ctrlType"].as_u64() {
            Some(1) => {
                check(
                    ctrl["sads"] == ""
                        && ctrl["sadb"] == ""
                        && stock.original == "2c095707150750570701670407",
                    "unknown built-in entry",
                )?;
                Ok("builtin")
            }
            Some(2) => {
                let t = row(&self.info["edidInfo"], "port", port)?;
                check(
                    t["dynamicEdid"] == true
                        && t["SADs"] == proposed.original
                        && t["SADB"] == stock.speaker
                        && ctrl["sadb"] == stock.speaker
                        && (ctrl["sads"] == stock.original || ctrl["sads"] == proposed.original),
                    "inconsistent dynamic template",
                )?;
                Ok("dynamic")
            }
            _ => Err("unknown LG selector"),
        }
    }
}

fn image(s: &str) -> Result<Vec<u8>> {
    check(
        matches!(s.len(), 512 | 1024) && s.bytes().all(|b| b.is_ascii_hexdigit()),
        "invalid EDID image",
    )?;
    decode(s)
}

// An oversized offer may lose DTS-HD or all DTS. Never evict a stock
// descriptor or truncate a display timing to make space.
fn fit(port: usize, data: &[u8], offer: Offer) -> Result<(Offer, Edit, Vec<u8>)> {
    let mut candidate = offer;
    loop {
        match edid::build(port, data, candidate) {
            Ok((edit, bytes)) => return Ok((candidate, edit, bytes)),
            Err("CTA full" | "C5 audio length") if candidate != Offer::Stock => {
                candidate = if candidate == Offer::Core {
                    Offer::Stock
                } else {
                    Offer::Core
                };
            }
            Err(e) => return Err(e),
        }
    }
}

fn generate(r: &Request) -> Result<Value> {
    let c = &r.before;
    let port = r.port;
    match r.profile {
        Hardware::Native => return Err("preserve native DTS"),
        Hardware::Unknown => return Err("unverified model or firmware"),
        Hardware::C5 => {}
    }
    check(c == &r.after, "connection or settings changed")?;
    check(
        c.connection != 0 && c.services != 0 && c.levels.iter().all(|v| *v <= 1),
        "missing connection evidence",
    )?;
    check(
        (1..=4).contains(&port) && c.levels[port - 1] == 1,
        "absent input",
    )?;
    let out = output(&c.state, &c.info, &c.menu, &c.levels)?;
    check(
        out.sink != Some(port)
            && !(c.info["arcHDMIPort"] == port && c.state["audioDeviceType"] == "arc"),
        "return channel",
    )?;

    let stock = image(&r.stock)?;
    let proposed = image(&r.proposed)?;
    let base = edid::plan(port, &stock, Offer::Stock)?;
    check(base.unchanged(), "stock already offers DTS")?;
    check(
        matches!(
            edid::advertised(port, &proposed)?,
            Advertised::NoDts | Advertised::Core | Advertised::CoreAndHd | Advertised::LimitedHd
        ),
        "unrecognized proposed DTS",
    )?;
    let (stripped, plain) = edid::build(port, &proposed, Offer::Stock)?;
    check(plain == stock, "unrelated EDID change")?;
    let path = c.path(port, &base, &stripped)?;
    // The measured built-in selector is the Optical entry. An ARC route
    // with that selector can be a transition, even with stable snapshots.
    check(
        path != "builtin" || !matches!(out.route, Route::Earc | Route::Arc),
        "unexpected built-in route",
    )?;
    let (wanted, reason) = c.choose(port, &out);
    let (offer, edit, result) = fit(port, &proposed, wanted)?;
    check(
        edid::build(port, &result, Offer::Stock)?.1 == stock,
        "stock round trip",
    )?;
    check(
        edid::plan(port, &result, offer)?.unchanged(),
        "unstable generation",
    )?;
    Ok(
        json!({"path":path,"route":out.route,"receiver":out.receiver,
        "reason":reason,"capacity_limited":wanted!=offer,
        "offer":edid::advertised(port,&result)?,"edit":edit,"image":edid::hex(&result)}),
    )
}

pub(in crate::device) fn replay() -> Result<()> {
    let results = edid::cases::<Request>()?
        .iter()
        .map(|r| {
            let result = generate(r).unwrap_or_else(|reason| json!({"deferred":reason}));
            json!({"port":r.port,"result":result})
        })
        .collect::<Vec<_>>();
    report(&json!(results))
}

#[cfg(test)]
mod tests;
