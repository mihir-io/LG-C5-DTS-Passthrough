//! Replay the two sides of LG's per-input table construction, without
//! launching a service, changing an LG table or issuing a hardware request.
use super::*;
mod handoff;
pub(in crate::device) use handoff::replay as handoff_replay;

// Epoch must change even if a receiver is replaced with an identical one.
// Attempt distinguishes two generations on the same socket in one epoch.
#[derive(Clone, Copy, Debug, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
struct Ticket {
    port: usize,
    epoch: u64,
    attempt: u64,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Invocation {
    ticket: Ticket,
    selector: u8,
    audio: String,
    speaker: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Observation {
    ticket: Ticket,
    image: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Trial {
    plan: Request,
    epoch: u64,
    call: Invocation,
    assembled: Option<Observation>,
    readback: Option<Observation>,
}

struct Prepared {
    epoch: u64,
    port: usize,
    selector: u8,
    supplied: Vec<u8>,
    speaker: Vec<u8>,
    replacement: Option<Vec<u8>>,
    target: Candidate,
}

struct Pending<'a> {
    ticket: Ticket,
    prepared: &'a Prepared,
}

fn bytes(raw: &str, max: usize) -> Result<Vec<u8>> {
    check(
        raw.len() <= 2 * max && raw.bytes().all(|b| b.is_ascii_hexdigit()),
        "invalid block",
    )?;
    if raw.is_empty() {
        Ok(Vec::new())
    } else {
        decode(raw)
    }
}

impl Prepared {
    // Allocate and validate away from the synchronous generation path.
    fn new(epoch: u64, plan: &Request) -> Result<Self> {
        check(epoch != 0, "absent epoch")?;
        let target = prepare(plan)?;
        let edit = &target.edit;
        let (selector, supplied) = match (target.path, edit.original.as_str()) {
            ("dynamic", raw) => (32, bytes(raw, 19)?),
            ("builtin", "2c095707150750570701670407") => (9, Vec::new()),
            ("builtin", "320957071507505707013d1ec05f7e07670407") => (19, Vec::new()),
            _ => return Err("unverified selector"),
        };
        let speaker = bytes(&edit.speaker, 4)?;
        let replacement = if edit.unchanged() {
            None
        } else {
            Some(bytes(&edit.target, 19)?)
        };
        Ok(Self {
            epoch,
            port: plan.port,
            selector,
            supplied,
            speaker,
            replacement,
            target,
        })
    }

    // Only comparisons of bounded data on entry. No allocation, waiting,
    // JSON, service calls or writes here or in the completion check.
    fn begin(
        &self,
        ticket: Ticket,
        selector: u8,
        audio: &[u8],
        speaker: &[u8],
    ) -> Result<Pending<'_>> {
        check(
            ticket.port == self.port && ticket.epoch == self.epoch && ticket.attempt != 0,
            "stale invocation",
        )?;
        check(
            selector == self.selector && audio == self.supplied && speaker == self.speaker,
            "different generation inputs",
        )?;
        Ok(Pending {
            ticket,
            prepared: self,
        })
    }
}

impl Pending<'_> {
    // None preserves LG's choice. Otherwise only this invocation's audio
    // field is supplied. No change to speaker data or shared defaults.
    fn local_audio(&self) -> Option<&[u8]> {
        self.prepared.replacement.as_deref()
    }

    fn finish(self, ticket: Ticket, assembled: &[u8]) -> Result<()> {
        check(ticket == self.ticket, "generation superseded")?;
        check(
            assembled == self.prepared.target.bytes,
            "unexpected assembled image",
        )
    }
}

fn run(t: &Trial) -> Result<Value> {
    let p = Prepared::new(t.epoch, &t.plan)?;
    let call = &t.call;
    let pending = p.begin(
        call.ticket,
        call.selector,
        &bytes(&call.audio, 19)?,
        &bytes(&call.speaker, 4)?,
    )?;
    let digest = &p.target.edit.after;
    let Some(assembled) = &t.assembled else {
        check(t.readback.is_none(), "readback without assembly")?;
        return Ok(
            json!({"phase":"prepared","local_audio":pending.local_audio().map(edid::hex),"expected":digest}),
        );
    };
    pending.finish(assembled.ticket, &image(&assembled.image)?)?;
    // Neither a successful service response nor the writer's comparison
    // cache is an independent read of the HDMI driver.
    let phase = phase(call.ticket, &p.target.bytes, t.readback.as_ref())?;
    Ok(json!({"phase":phase,"expected":digest}))
}

fn phase(ticket: Ticket, expected: &[u8], readback: Option<&Observation>) -> Result<&'static str> {
    if let Some(observed) = readback {
        check(observed.ticket == ticket, "stale readback")?;
        check(
            image(&observed.image)? == expected,
            "driver readback mismatch",
        )?;
        Ok("readback_match")
    } else {
        Ok("assembled")
    }
}

pub(in crate::device) fn replay() -> Result<()> {
    let cases = edid::cases::<Trial>()?;
    let results = cases
        .iter()
        .map(|t| {
            let result = run(t).unwrap_or_else(|reason| json!({"deferred":reason}));
            json!({"port":t.plan.port,"result":result})
        })
        .collect::<Vec<_>>();
    report(&json!(results))
}

#[cfg(test)]
mod tests;
