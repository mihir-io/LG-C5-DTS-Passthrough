//! Alternative replay at the return from LG's table generator, before
//! comparison or publication. No previous full EDID is required.
use super::*;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Capture {
    profile: Hardware,
    epoch: u64,
    before: Context,
    after: Context,
    call: Invocation,
    assembled: Observation,
    readback: Option<Observation>,
}

struct Recipe {
    ticket: Ticket,
    original: Vec<u8>,
    speaker: Vec<u8>,
    choices: Vec<Vec<u8>>,
    reason: &'static str,
}

impl Recipe {
    // Interpret selector numbers only for this verified C5 profile. The
    // audio templates come from paired stock and trial observations.
    fn prepare(t: &Capture) -> Result<Self> {
        let call = &t.call;
        let ticket = call.ticket;
        let port = ticket.port;
        let c = &t.before;
        let out = context(t.profile, port, c, &t.after)?;
        check(
            t.epoch != 0 && ticket.epoch == t.epoch && ticket.attempt != 0,
            "stale invocation",
        )?;
        let speaker = bytes(&call.speaker, 4)?;
        let original = match call.selector {
            9 if call.audio.is_empty() => decode("2c095707150750570701670407")?,
            19 if call.audio.is_empty() => decode("320957071507505707013d1ec05f7e07670407")?,
            32 => bytes(&call.audio, 19)?,
            _ => return Err("unverified selector"),
        };
        check(
            matches!(
                edid::advertised_audio(&original)?,
                Advertised::NoDts
                    | Advertised::Core
                    | Advertised::CoreAndHd
                    | Advertised::LimitedHd
            ),
            "unrecognized proposed DTS",
        )?;
        let plain = edid::audio_for(&original, Offer::Stock)?;
        let stock = edid::hex(&plain);
        let sp = edid::hex(&speaker);
        let path = c.path(port, &stock, &edid::hex(&original), &sp, out.route)?;
        check(
            matches!(
                (path, call.selector, stock.as_str(), sp.as_str()),
                ("builtin", 9 | 19, "2c095707150750570701670407", "")
                    | ("dynamic", 32, "26095707150750" | "29095707150750670400", "")
                    | (
                        "dynamic",
                        32,
                        "2c0f7f07150750570600675400" | "2c0f7f07150750570600670400",
                        "835f0000"
                    )
            ),
            "unmeasured C5 audio template",
        )?;

        let (wanted, reason) = c.choose(port, &out);
        let mut choices = Vec::with_capacity(3);
        if matches!(wanted, Offer::LimitedHd(_)) {
            choices.push(edid::audio_for(&original, wanted)?);
        }
        if wanted != Offer::Stock {
            choices.push(edid::audio_for(&original, Offer::Core)?);
        }
        choices.push(plain);
        Ok(Self {
            ticket,
            original,
            speaker,
            choices,
            reason,
        })
    }

    // The only input image here is this invocation's complete output.
    // A rejected scratch buffer must never be forwarded to the writer.
    // No allocation, service queries or retries against hardware.
    fn stage(&self, ticket: Ticket, assembled: &[u8], scratch: &mut [u8]) -> Result<bool> {
        check(self.ticket == ticket, "generation superseded")?;
        for (i, choice) in self.choices.iter().enumerate() {
            match edid::stage(
                ticket.port,
                assembled,
                &self.original,
                &self.speaker,
                choice,
                scratch,
            ) {
                Ok(()) => return Ok(i != 0),
                Err("CTA full") => continue,
                Err(e) => return Err(e),
            }
        }
        Err("no fitting audio choice")
    }
}

fn run(t: &Capture) -> Result<Value> {
    let recipe = Recipe::prepare(t)?;
    let current = image(&t.assembled.image)?;
    let mut scratch = [0u8; 512];
    let result = &mut scratch[..current.len()];
    let limited = recipe.stage(t.assembled.ticket, &current, result)?;
    let phase = phase(recipe.ticket, result, t.readback.as_ref())?;
    Ok(
        json!({"phase":phase,"reason":recipe.reason,"capacity_limited":limited,
        "offer":edid::advertised(recipe.ticket.port,result)?,"changed":result!=current.as_slice(),
        "expected":sha(result),"image":edid::hex(result)}),
    )
}

pub(in crate::device) fn replay() -> Result<()> {
    let inputs = edid::cases::<Capture>()?;
    let results = inputs
        .iter()
        .map(|t| {
            let result = run(t).unwrap_or_else(|reason| json!({"deferred":reason}));
            json!({"port":t.call.ticket.port,"result":result})
        })
        .collect::<Vec<_>>();
    report(&json!(results))
}

#[cfg(test)]
mod tests;
