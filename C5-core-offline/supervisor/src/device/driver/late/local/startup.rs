//! Untimed startup for the qualified eARC path. The listener cannot insert
//! or remove anything. A second process reconstructs the candidate without
//! accepting a port, codec, mixer operation or address over the pipe.
use super::*;
use crate::device::launcher::{Backend, Policy};
use std::cell::Cell;
mod opening;
mod shutdown;
mod viewer;
use opening::Opening;

pub(in crate::device) struct Tv {
    opening: Cell<Option<Opening>>,
    prepared: Cell<Option<(Policy, u64, Box<Rejected>)>>,
    shutdown: shutdown::Monitor,
}

impl Tv {
    pub(in crate::device) fn empty() -> Self {
        Self {
            opening: Cell::new(None),
            prepared: Cell::new(None),
            shutdown: shutdown::Monitor::default(),
        }
    }
    // Each process makes its own observation before expensive image checks.
    // No timestamp, duration or readiness flag is accepted from its peer.
    pub(in crate::device) fn open() -> Self {
        let opening = Opening::capture();
        #[cfg(feature = "boot-lab")]
        if let Err(reason) = &opening {
            eprintln!("opening: {reason}");
        }
        Self {
            opening: Cell::new(opening.ok()),
            ..Self::empty()
        }
    }

    // Owner only. Reconstruct an already observed DTS failure while the
    // listener is reading its own snapshot. No receipt or driver operation
    // is allowed here. A later ticket must still match and the owner must
    // verify the live path after the handshake, before spending permission.
    pub(in crate::device) fn preview(&self, policy: Policy) {
        let Some(open) = self.opening.take() else {
            return;
        };
        let target = open.rejected_at();
        if let Ok(Candidate(Kind::Stream(r))) = identify(policy, 0, Some(open)) {
            let at = now();
            if r.proof.rejected == target && r.deadline.valid(at, standby::awake()) {
                #[cfg(feature = "boot-lab")]
                eprintln!("owner preview {at} rejected {target}");
                self.prepared.set(Some((policy, at, r)));
            }
        }
    }

    fn current(&self, policy: Policy, at: u64, awake: u64) -> Option<Candidate> {
        let (original, ready, r) = self.prepared.take()?;
        (original == policy
            && at
                .checked_sub(ready)
                .is_some_and(|elapsed| elapsed < 1_000_000)
            && r.deadline.valid(at, awake))
        .then_some(Candidate(Kind::Stream(r)))
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Feed {
    Idle(u64, [u64; 4]),
    Parked(Link),
    Drained(Link),
    DrainedIdle(Link),
}

#[derive(Clone, PartialEq, Debug)]
struct Quiet {
    front: String,
    state: Idle,
    underflow: u64,
    offer: String,
    first: String,
    stopped: Option<Box<Frame>>,
    // Only stopped graphs require supplemental HDMI transport evidence.
    feed: Option<Feed>,
}

impl Quiet {
    fn continues(&self, next: &Self) -> bool {
        let (a, b, counter_ok) = match (self.feed, next.feed) {
            // The two-channel empty PCM FIFO keeps counting. The
            // zero-channel drained output must have no underflows.
            (Some(Feed::Parked(a)), Some(Feed::Parked(b))) => {
                (a, b, next.underflow > self.underflow)
            }
            (Some(Feed::Drained(a)), Some(Feed::Drained(b))) => {
                (a, b, next.underflow == self.underflow)
            }
            (Some(Feed::DrainedIdle(a)), Some(Feed::DrainedIdle(b))) => {
                if a.audio != b.audio || a.generation != b.generation || b.video <= a.video {
                    return false;
                }
                let mut projected = self.clone();
                projected.feed = next.feed;
                return projected == *next;
            }
            _ => return self == next,
        };
        if a.generation != b.generation || b.audio <= a.audio || b.video <= a.video || !counter_ok {
            return false;
        }
        let mut projected = self.clone();
        projected.feed = next.feed;
        projected.underflow = next.underflow;
        projected == *next
    }
}

// A source can close its device but leave LG reporting the previous
// encoded format. Require a live video heartbeat on the same link with
// no new audio InfoFrames or clock/format changes. These observations
// only supplement the stopped decoder and output graph checks.
fn idle_events(a: Link, b: Link, us: u64) -> Option<(u64, [u64; 4])> {
    ((60_000..=500_000).contains(&us)
        && a.generation == b.generation
        && a.audio != 0
        && a.audio == b.audio
        && b.video
            .checked_sub(a.video)
            .is_some_and(|n| (1..=us / 1000 + 12).contains(&n)))
    .then_some((a.audio, a.generation))
}

fn retained_events(port: usize) -> Result<(u64, [u64; 4])> {
    let at = now();
    let a = Link::read(port)?;
    sleep(95);
    let b = Link::read(port)?;
    idle_events(a, b, now().saturating_sub(at)).ok_or("unconfirmed HDMI idle")
}

// A retained encoded label still needs a stationary audio counter.
// PCM goes through the full decoder and transport checks below.
fn retained_encoded_port(f: &Frame, front: &str, release: bool, id: u64) -> Option<usize> {
    if front != "manager"
        || !release
        || id == 0
        || f.owner != id
        || !f.clocked()
        || !matches!(
            (f.hdmi[2].as_str(), f.hdmi[3].as_str()),
            ("DTS", "48000") | ("DTS_HD", "192000")
        )
        || !f.output(true)
        || f.outputs.1[4..] != ["PCM", "1", "0", "0"]
        || f.outputs.2[3..] != ["PCM", "1", "0"]
        || f.outputs.3[1..] != ["1", "0"]
        || f.decoders.len() != 2
    {
        return None;
    }
    let slot = f
        .decoders
        .iter()
        .position(|d| d[1..] == ["0", "1", "UNKNOWN", "2", "1"])?;
    if f.decoders[1 - slot] != ["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"] {
        return None;
    }
    (1..=4).find(|&p| driver_index(p).is_ok_and(|i| f.decoders[slot][0] == format!("HDMI_PORT{i}")))
}

// Behind the manager LG can leave a muted stereo slot parked and
// either close the peer or park it on another input. The label on the empty
// return output remains Pass-Through even though its codec type is PCM.
// This is a release-only case. A stream clock alone is never sufficient.
fn parked_pcm_port(f: &Frame, front: &str, release: bool, id: u64) -> Option<usize> {
    if front != "manager"
        || !release
        || id == 0
        || f.owner != id
        || !f.clocked()
        || f.hdmi[2..4] != ["PCM", "48000"]
        || !f.output(true)
        || f.outputs.1[4..] != ["PCM", "1", "0", "0"]
        || f.outputs.2[3..] != ["Pass-Through", "1", "2"]
        || f.outputs.3[1..] != ["1", "2"]
        || f.decoders.len() != 2
    {
        return None;
    }
    let slot = f
        .decoders
        .iter()
        .position(|d| d[1..] == ["0", "1", "PCM", "2", "1"])?;
    let other = &f.decoders[1 - slot];
    let socket = |name: &str| {
        (1..=4).find(|&p| driver_index(p).is_ok_and(|i| name == format!("HDMI_PORT{i}")))
    };
    let source = socket(&f.decoders[slot][0])?;
    (other == &CLOSED_SLOT
        || (other[1..] == ["0", "1", "UNKNOWN", "0", "1"] && socket(&other[0])? != source))
        .then_some(source)
}

fn parked_live(frame: Frame, feed: Link) -> Result<Quiet> {
    if frame.decoders.iter().any(|d| d == &CLOSED_SLOT) {
        let a = text("/proc/lgtv-driver/audio/adec.p0")?;
        let b = text("/proc/lgtv-driver/audio/adec.p1")?;
        let requests = checked_requests(&frame, [&a, &b])?;
        check(
            frame.decoders.iter().zip(requests).all(|(d, r)| {
                if d == &CLOSED_SLOT {
                    r == "UNKNOWN"
                } else {
                    r == "PCM"
                }
            }),
            "changed PCM request",
        )?;
    }
    parked_sample(frame, feed)
}

fn parked_sample(mut frame: Frame, feed: Link) -> Result<Quiet> {
    let underflow = frame.underflow()?;
    // Keep the numeric counter for monotonic comparison. All other
    // optical/ARC fields still participate in exact frame equality.
    frame.arc_fields["Underflow"] = Value::Null;
    frame.begin = 0;
    frame.end = 0;
    frame.outputs.0 = 0;
    Ok(Quiet {
        front: "manager".into(),
        state: Idle::Silent,
        underflow,
        offer: frame.edid.clone(),
        first: frame.input1.clone(),
        stopped: Some(Box::new(frame)),
        feed: Some(Feed::Parked(feed)),
    })
}

const CLOSED_SLOT: [&str; 6] = ["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"];

fn empty_return(f: &Frame, front: &str, release: bool, id: u64) -> bool {
    release
        && front == "manager"
        && id != 0
        && f.owner == id
        && f.decoders.len() == 2
        && f.output(true)
        && f.outputs.1[4..] == ["PCM", "1", "0", "0"]
        && f.outputs.2[3..] == ["PCM", "1", "0"]
        && f.outputs.3[1..] == ["1", "0"]
}

// LG can detach the HDMI viewer completely. Only a disconnected,
// clockless input with two independently confirmed closed slots qualifies.
// A missing or unrecognized format on a connected input never qualifies.
fn disconnected(f: &Frame, front: &str, release: bool, id: u64) -> bool {
    empty_return(f, front, release, id)
        && f.hdmi == ["0", "0", "UNKNOWN", "0", "0", "0"]
        && f.decoders.iter().all(|d| d == &CLOSED_SLOT)
}

// A running source can keep its HDMI InfoFrames and old clock after
// webOS detaches the audio path. Only the foreground manager can retire
// the existing owner in this state. Either decoder starting vetoes it.
fn drained_slot(f: &Frame, front: &str, release: bool, id: u64) -> Option<(usize, usize)> {
    if !empty_return(f, front, release, id)
        || f.hdmi[0] != "1"
        || !f.hdmi[4..]
            .iter()
            .all(|n| n.parse::<u64>().is_ok_and(|n| n > 0))
        || !f.hdmi[3].parse::<u32>().is_ok_and(|n| n > 0)
    {
        return None;
    }
    // There is no port ambiguity when the other decoder is closed.
    // The HDMI carrier continues while the TV app is in front. Its
    // rate must stay stable, but it is not the decoder's source rate.
    // Require both complete slot reports in drained_frame and continuity
    // of the identified link before allowing this owner to retire.
    if let Some(closed) = f.decoders.iter().position(|d| d == &CLOSED_SLOT) {
        let slot = 1 - closed;
        let row = &f.decoders[slot];
        let stopped = row[1..] == ["0", "1", "UNKNOWN", "2", "1"]
            || row[1..] == ["0", "1", "UNKNOWN", "0", "1"]
            || row[1..] == ["0", "1", "PCM", "2", "1"];
        if !stopped || f.hdmi[1..3] != ["1", "PCM"] {
            return None;
        }
        let port =
            (1..=4).find(|&p| driver_index(p).is_ok_and(|i| row[0] == format!("HDMI_PORT{i}")))?;
        return Some((slot, port));
    }
    // A previous input can leave a stopped 48 kHz PCM slot behind.
    // Match its clock to the selected input before assigning either role.
    // The other slot can have zero or two output channels after teardown.
    let pcm = f
        .decoders
        .iter()
        .position(|d| d[1..] == ["0", "1", "PCM", "2", "1"]);
    let slot = match pcm {
        Some(i) if f.hdmi[1..4] == ["1", "PCM", "48000"] => i,
        Some(i) if f.hdmi[3] != "48000" => {
            let candidate = &f.decoders[1 - i];
            if candidate[1..4] != ["0", "1", "UNKNOWN"]
                || !matches!(candidate[4].as_str(), "0" | "2")
                || candidate[5] != "1"
            {
                return None;
            }
            1 - i
        }
        Some(_) => return None,
        None => f
            .decoders
            .iter()
            .position(|d| d[1..] == ["0", "1", "UNKNOWN", "2", "1"])?,
    };
    let other = &f.decoders[1 - slot];
    let socket = |name: &str| {
        (1..=4).find(|&p| driver_index(p).is_ok_and(|i| name == format!("HDMI_PORT{i}")))
    };
    let port = socket(&f.decoders[slot][0])?;
    let vacant = other[1..] == ["0", "1", "UNKNOWN", "0", "1"];
    let previous = pcm == Some(1 - slot)
        || (pcm == Some(slot) && other[1..] == ["0", "1", "UNKNOWN", "2", "1"]);
    ((vacant || previous) && socket(&other[0])? != port).then_some((slot, port))
}

// Check live decoder telemetry in addition to Frame's basic slot sample.
// A requested format alone does not establish what the decoder is doing.
fn checked_requests(f: &Frame, rows: [&str; 2]) -> Result<[String; 2]> {
    use crate::device::audio::fields;
    let mut requests = [String::new(), String::new()];
    for (i, row) in rows.into_iter().enumerate() {
        let v = fields(
            row,
            "",
            [
                "Connect",
                "Start",
                "Mute",
                "CurCodec",
                "SrcChannel",
                "Open",
                "SrcCodec",
                "SrcBitrate",
                "SrcSamplingRate",
                "OutputCodec",
                "OutputChannel",
                "UserCodec",
            ],
        )?;
        let pcm = v[3] == "PCM";
        let source = if pcm {
            ["PCM", "0", "48000", "PCM"]
        } else {
            ["UNKNOWN", "0", "0", "PCM"]
        };
        check(
            v[..6] == f.decoders[i] && v[6..10] == source && v[10] == v[4],
            "decoder not drained",
        )?;
        requests[i] = v[11].clone();
    }
    Ok(requests)
}

// An HDMI viewer may keep the request and mute bit from its last track.
// The caller must first cross-check both complete decoder records. Require
// exactly one unmuted, stopped slot, no current source or output channels,
// and either a closed peer or a different stopped, muted HDMI binding.
// This identifies a viewer. It cannot by itself authorize release.
fn cached_slot(f: &Frame, requests: &[String; 2]) -> Option<usize> {
    if f.decoders.len() != 2
        || f.outputs.1 != ["0", "0", "0", "1", "PCM", "1", "0", "0"]
        || f.arc_on != "0"
        || f.outputs.2[4..] != ["1", "0"]
        || f.outputs.3 != ["On", "1", "0"]
    {
        return None;
    }
    let port = |d: &[String; 6]| {
        (1..=4).find(|&p| driver_index(p).is_ok_and(|i| d[0] == format!("HDMI_PORT{i}")))
    };
    let stopped = |d: &[String; 6]| {
        d[1] == "0" && d[3] == "UNKNOWN" && matches!(d[4].as_str(), "0" | "2") && d[5] == "1"
    };
    let slot = f.decoders.iter().position(|d| stopped(d) && d[2] == "0")?;
    let active_port = port(&f.decoders[slot])?;
    if !matches!(requests[slot].as_str(), "DTS" | "DTS_HD" | "PCM") {
        return None;
    }
    let peer = &f.decoders[1 - slot];
    if peer == &CLOSED_SLOT {
        return (requests[1 - slot] == "UNKNOWN").then_some(slot);
    }
    (stopped(peer)
        && peer[2] == "1"
        && port(peer)? != active_port
        && matches!(
            requests[1 - slot].as_str(),
            "UNKNOWN" | "PCM" | "DTS" | "DTS_HD"
        ))
    .then_some(slot)
}

fn drained_frame(mut f: Frame, slot: usize, rows: [&str; 2]) -> Result<Frame> {
    let requests = checked_requests(&f, rows)?;
    let requested = requests[slot].clone();
    for (i, v) in f.decoders.iter().enumerate() {
        if i != slot {
            // A retained PCM source must match the exact stopped stereo
            // telemetry above, including its 48 kHz clock. A slot with
            // unknown source format must have no source clock at all.
            let expected = if v[4] == "2" { "PCM" } else { "UNKNOWN" };
            check(requests[i] == expected, "secondary decoder requested")?;
        }
    }
    check(
        matches!(
            requested.as_str(),
            "PCM" | "AC3" | "EAC3" | "MAT" | "TRUEHD" | "DTS" | "DTS_HD"
        ) && ((f.hdmi[1] == "1" && f.hdmi[2] == requested) || f.hdmi[1..3] == ["0", "NO_AUDIO"]),
        "unconfirmed stopped format",
    )?;
    // Only the live AudioData flag and its matching NO_AUDIO label can
    // oscillate. Preserve request, timing, slot identity, output counters
    // and every other field in the full release-window comparison.
    f.hdmi[1] = "drained".into();
    f.hdmi[2] = requested;
    f.begin = 0;
    f.end = 0;
    f.outputs.0 = 0;
    Ok(f)
}

// After HDMI audio closes, LG can retain a valid-looking PCM clock.
// Distinguish this from a live carrier across the full release window.
// Both endpoints must independently pass the two-slot drain checks.
fn drained_transport(input: &[String; 6], a: Link, b: Link, us: u64) -> Result<(Feed, Feed)> {
    if a.advances(b, us) {
        return Ok((Feed::Drained(a), Feed::Drained(b)));
    }
    check(
        input[1..3] == ["1", "PCM"]
            && matches!(input[3].as_str(), "48000" | "192000")
            && idle_events(a, b, us).is_some(),
        "drained link changed",
    )?;
    Ok((Feed::DrainedIdle(a), Feed::DrainedIdle(b)))
}

fn drained_sample(f: Frame, slot: usize, feed: Feed) -> Result<Quiet> {
    let a = text("/proc/lgtv-driver/audio/adec.p0")?;
    let b = text("/proc/lgtv-driver/audio/adec.p1")?;
    let frame = drained_frame(f, slot, [&a, &b])?;
    Ok(Quiet {
        front: "manager".into(),
        state: Idle::Silent,
        underflow: frame.underflow()?,
        offer: frame.edid.clone(),
        first: frame.input1.clone(),
        stopped: Some(Box::new(frame)),
        feed: Some(feed),
    })
}

// The management UI can ask an existing owner to retire. It is never a
// candidate for insertion or for a PCM route. As on Home, the placeholder
// port reads the shared decoder graph and EDID only.
fn quiet_port(front: &str, release: bool, id: u64) -> Result<(usize, bool)> {
    match front {
        "home" => Ok((1, false)),
        "manager" if release && id != 0 => Ok((1, false)),
        "1" | "2" | "3" | "4" => Ok(((front.as_bytes()[0] - b'0') as usize, true)),
        _ => Err("no stable foreground"),
    }
}
fn read_quiet(id: u64) -> Result<Quiet> {
    quiet_sample(id, false)
}
fn release_sample(id: u64) -> Result<Quiet> {
    check(id != 0, "missing owner for release")?;
    quiet_sample(id, true)
}
// Read-only hint for the UI. Only the owning worker can prove a stable
// quiet window and release the driver. These samples never authorize it.
pub(in crate::device) fn release_progress() -> &'static str {
    let id = match owner() {
        Ok(0) => return "restoring",
        Ok(id) => id,
        Err(_) => return "unconfirmed",
    };
    if active().is_err() {
        return "power";
    }
    match release_sample(id) {
        Ok(_) => "checking",
        Err(_) if viewer::is_pending(id) => "detaching",
        Err("active decoder") => "decoder",
        _ => "unconfirmed",
    }
}

fn quiet_sample(id: u64, release: bool) -> Result<Quiet> {
    let front = foreground()?;
    let (port, hdmi) = quiet_port(&front, release, id)?;
    let mut f = Frame::read(port)?;
    if disconnected(&f, &front, release, id) {
        let a = text("/proc/lgtv-driver/audio/adec.p0")?;
        let b = text("/proc/lgtv-driver/audio/adec.p1")?;
        check(
            checked_requests(&f, [&a, &b])? == ["UNKNOWN", "UNKNOWN"]
                && foreground()? == front
                && owner()? == id
                && number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0,
            "disconnected decoder changed",
        )?;
        f.begin = 0;
        f.end = 0;
        f.outputs.0 = 0;
        return Ok(Quiet {
            front,
            state: Idle::Silent,
            underflow: f.underflow()?,
            offer: f.edid.clone(),
            first: f.input1.clone(),
            stopped: Some(Box::new(f)),
            feed: None,
        });
    }
    if let Some((slot, source)) = drained_slot(&f, &front, release, id) {
        f.edid = edid(source)?;
        let start = now();
        let a = Link::read(source)?;
        let input = f.hdmi.clone();
        let mut before = drained_sample(f, slot, Feed::Drained(a))?;
        sleep(95);
        let b = Link::read(source)?;
        let (first, last) = drained_transport(&input, a, b, now().saturating_sub(start))?;
        before.feed = Some(first);
        let frame = Frame::read(source)?;
        check(
            drained_slot(&frame, &front, release, id) == Some((slot, source))
                && (!matches!(last, Feed::DrainedIdle(_)) || frame.hdmi == input),
            "drained path changed",
        )?;
        let after = drained_sample(frame, slot, last)?;
        check(
            before.continues(&after)
                && foreground()? == front
                && owner()? == id
                && number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0,
            "drained output changed",
        )?;
        return Ok(after);
    }
    if let Some(source) = parked_pcm_port(&f, &front, release, id) {
        f.edid = edid(source)?;
        let start = now();
        let link = Link::read(source)?;
        let before = parked_live(f, link)?;
        sleep(95);
        let next = Link::read(source)?;
        check(
            link.advances(next, now().saturating_sub(start)),
            "PCM transport changed",
        )?;
        let frame = Frame::read(source)?;
        check(
            parked_pcm_port(&frame, &front, release, id) == Some(source),
            "PCM graph changed",
        )?;
        let after = parked_live(frame, next)?;
        check(
            before.continues(&after)
                && foreground()? == front
                && owner()? == id
                && number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0,
            "unconfirmed stopped PCM",
        )?;
        return Ok(after);
    }
    if let Some(source) = retained_encoded_port(&f, &front, release, id) {
        let (audio, generation) = retained_events(source)?;
        // Include the bound input's EDID, decoder slots, output formats,
        // clocks and underflows in the existing stable-window comparison.
        f.edid = edid(source)?;
        f.begin = 0;
        f.end = 0;
        f.outputs.0 = 0;
        check(
            foreground()? == front && owner()? == id,
            "changed during release",
        )?;
        return Ok(Quiet {
            front,
            state: Idle::Silent,
            underflow: f.underflow()?,
            offer: f.edid.clone(),
            first: f.input1.clone(),
            stopped: Some(Box::new(f)),
            feed: Some(Feed::Idle(audio, generation)),
        });
    }
    let state = idle_state(&f, port).ok_or_else(|| {
        if f.decoders.iter().any(|d| d[1] == "1") {
            "active decoder"
        } else {
            "unconfirmed stopped graph"
        }
    })?;
    check(
        f.owner == id
            && foreground()? == front
            && match state {
                Idle::Pcm(slot) => {
                    hdmi && slot < 2
                        && f.hdmi[3] == "48000"
                        && f.outputs.3[1..] == ["1", "2"]
                        && f.decoders[slot][4] == "2"
                }
                Idle::Silent => f.hdmi[1] == "0" && f.hdmi[3..] == ["0", "0", "0"],
            },
        "startup graph not quiet",
    )?;
    Ok(Quiet {
        front,
        state,
        underflow: f.underflow()?,
        offer: f.edid,
        first: f.input1,
        stopped: None,
        feed: None,
    })
}

struct Waiting {
    route: String,
    before: Quiet,
}
struct Rejected {
    snapshot: Snapshot,
    proof: Proof,
    deadline: opening::Deadline,
}
enum Kind {
    Quiet(Waiting),
    Stream(Box<Rejected>),
}
pub(in crate::device) struct Candidate(Kind);

// This stays in the controller. The replacement owner still derives
// every field of the ticket independently from its own observations.
#[derive(Clone, Copy, Default)]
pub(in crate::device) struct Wake(continuity::Checkpoint);
impl Wake {
    pub(in crate::device) fn parked(c: &Candidate, resident: u64, released: u64) -> Self {
        let verified = match &c.0 {
            Kind::Stream(r) => r.proof.request.map(|request| (request, resident)),
            Kind::Quiet(_) => None,
        };
        Self(continuity::Checkpoint { released, verified })
    }
}

#[cfg(feature = "boot-lab")]
impl Candidate {
    pub(in crate::device) fn describe(&self, phase: &str) {
        match &self.0 {
            Kind::Quiet(_) => eprintln!("{phase} {} quiet", now()),
            Kind::Stream(r) => eprintln!(
                "{phase} {} {} rejected {}",
                now(),
                r.proof.sig.name,
                r.proof.rejected
            ),
        }
    }
}

fn active() -> Result<()> {
    let state = luna("power", json!({}))?;
    check(
        state["state"] == "Active" && state.get("processing").is_none(),
        "power transition",
    )
}
pub(in crate::device) fn awake_for_launch() -> bool {
    active().is_ok() && idle::health().is_ok()
}
fn preconditions() -> Result<()> {
    active()?;
    idle::health()?;
    check(
        owner()? == 0
            && absent()?
            && model()? == profile::TRIAL
            && database()? == [DB, profile::CHANGED],
        "startup ownership",
    )
}

fn identify(policy: Policy, after: u64, opening: Option<Opening>) -> Result<Candidate> {
    preconditions()?;
    let input = Frame::input()?;
    if let Some(sig) = first::hint(&input) {
        let s = Snapshot::capture(true)?;
        let events = cfg!(feature = "event-startup");
        let floor = if events {
            after
        } else {
            opening
                .as_ref()
                .map_or_else(|| opening::history(after, now()), |v| v.history(after))
        };
        let p = Proof::read(&s, floor, events)?;
        check(p.sig.code == sig.code, "changed format")?;
        let deadline = opening::deadline(opening.as_ref(), &s, &p, now())?;
        // At boot LG may still be publishing the DTS profile. Decline the
        // candidate before sending a ticket or spending a permission.
        p.context(&s, 0)?;
        return Ok(Candidate(Kind::Stream(Box::new(Rejected {
            snapshot: s,
            proof: p,
            deadline,
        }))));
    }
    check(policy == Policy::PowerOn, "no first DTS stream")?;
    let before = read_quiet(0)?;
    let route = standalone::startup_ready()?;
    check(read_quiet(0)? == before, "no stable startup graph")?;
    Ok(Candidate(Kind::Quiet(Waiting { route, before })))
}

pub(in crate::device) struct Listener {
    policy: Policy,
    wake: Wake,
    window: first::Window,
    next: u64,
    previous: Option<(String, Value)>,
}

impl Listener {
    #[cfg(any(test, feature = "boot-lab"))]
    pub(in crate::device) fn new(policy: Policy) -> Self {
        Self::since(policy, Wake::default())
    }
    pub(in crate::device) fn since(policy: Policy, wake: Wake) -> Self {
        Self {
            policy,
            wake,
            window: first::Window::new(wake.0.released),
            next: 0,
            previous: None,
        }
    }

    // First sample may cover a stream rejected just before the service
    // started. A subsequent source or service transition resets the evidence.
    fn boundary(&mut self, at: u64, identity: (String, Value)) {
        if self.previous.as_ref().is_some_and(|last| *last != identity) {
            self.window = first::Window::new(at);
        }
        self.previous = Some(identity)
    }

    fn poll(&mut self, t: u64, input: &[String; 6]) -> Option<(Option<u32>, u64)> {
        // A sampled non-DTS boundary already excludes the old stream.
        // Keep that floor when the next clock appears on another socket.
        if first::hint(input).is_none() {
            self.previous = None
        }
        let hint = self.window.poll(t, input);
        let floor = match hint {
            Some(_) if cfg!(feature = "event-startup") => self.window.boundary(),
            Some((_, floor)) => floor,
            None if first::hint(input).is_some() || self.policy == Policy::FirstStream => {
                return None
            }
            None => {
                // Avoid running diagnostics or reading logs during Dolby.
                if t < self.next || !matches!(input[2].as_str(), "PCM" | "NO_AUDIO") {
                    return None;
                }
                self.next = t + 1_500_000;
                t
            }
        };
        Some((hint.map(|h| h.0), floor))
    }
    pub(in crate::device) fn sample(&mut self, tv: &Tv) -> Result<Option<Candidate>> {
        let opening = tv.opening.take();
        let t = now();
        let Ok(input) = Frame::input() else {
            self.window = first::Window::new(t);
            self.previous = None;
            sleep(900);
            return Ok(None);
        };
        let Some((hint, floor)) = self.poll(t, &input) else {
            return Ok(None);
        };
        if owner()? != 0 {
            return Err("another driver appeared");
        }
        let (Ok(front), Ok(services)) = (foreground(), services()) else {
            self.window = first::Window::new(t);
            self.previous = None;
            sleep(400);
            return Ok(None);
        };
        let identity = (front, services);
        let changed = self.previous.as_ref().is_some_and(|prev| *prev != identity);
        self.boundary(t, identity);
        if changed {
            return Ok(None);
        }
        let c = match identify(self.policy, floor, opening) {
            Ok(c) => c,
            Err(_reason) => {
                crate::device::launcher::syslog::reason("listener_wait", _reason);
                #[cfg(feature = "boot-lab")]
                eprintln!("listener: {_reason}");
                return Ok(None);
            }
        };
        match (&c.0, hint) {
            (Kind::Stream(r), Some(code))
                if r.proof.sig.code == code
                    && r.proof
                        .request
                        .is_none_or(|req| self.wake.0.permits(req, floor))
                    && self.previous.as_ref().is_some_and(|(f, s)| {
                        *f == r.snapshot.front && *s == r.snapshot.services
                    }) => {}
            (Kind::Quiet(_), None) if self.policy == Policy::PowerOn => (),
            _ => return Ok(None),
        }
        match &c.0 {
            Kind::Quiet(_) => {
                crate::device::launcher::syslog::detail("candidate", format_args!("source=idle"))
            }
            Kind::Stream(r) => crate::device::launcher::syslog::detail(
                "candidate",
                format_args!(
                    "source=stream codec={} rejection_age_ms={}",
                    r.proof.sig.name,
                    now().saturating_sub(r.proof.rejected) / 1000
                ),
            ),
        }
        Ok(Some(c))
    }
}

type Release = (Quiet, crate::Stats);

fn continuous(last: Option<&Release>, next: Option<&Release>) -> bool {
    matches!((last, next), (Some((a, stats)), Some((b, current))) if
        stats == current && a.continues(b))
}

fn quiet_release(id: u64) -> Result<()> {
    // Do not change inputs to create a release opportunity. Loss of the
    // controller cannot make a live or ambiguous unload safe.
    let mut last = None;
    let mut since = standby::awake();
    for _ in 0..60 {
        check(owner()? == id, "driver replaced at release")?;
        let sample = release_sample(id)
            .and_then(|q| Ok((q, counters()?)))
            .inspect_err(|e| crate::device::launcher::syslog::reason("release_wait", e))
            .ok();
        if !continuous(last.as_ref(), sample.as_ref()) {
            since = standby::awake();
        } else if standby::awake().saturating_sub(since) >= 2_100_000
            && active().is_ok()
            && continuous(sample.as_ref(), Some(&(release_sample(id)?, counters()?)))
        {
            return Ok(());
        }
        last = sample;
        sleep(125);
    }
    Err("busy audio route, leaving permission spent")
}

impl Backend for Tv {
    fn watch_profiles(&self) -> bool {
        !cfg!(feature = "boot-lab")
    }
    type Candidate = Candidate;
    fn identify(&self, policy: Policy) -> Result<Candidate> {
        if let Some(candidate) = self.current(policy, now(), standby::awake()) {
            return Ok(candidate);
        }
        identify(policy, 0, self.opening.take())
    }
    fn ticket(c: &Candidate) -> Result<String> {
        match &c.0 {
            Kind::Stream(r) => r.proof.ticket(&r.snapshot),
            Kind::Quiet(q) => Ok(sha(format!("quiet:{}:{:?}", q.route, q.before).as_bytes())),
        }
    }
    fn verify(&self, c: &Candidate) -> Result<()> {
        preconditions()?;
        match &c.0 {
            Kind::Stream(r) => {
                let p = &r.proof;
                let s = &r.snapshot;
                p.advancing(s, 0, || p.context(s, 0))?;
                p.check_stopped(s)?;
                p.fresh(s)?;
                #[cfg(feature = "boot-lab")]
                eprintln!("verify {}", now().saturating_sub(p.rejected));
                check(
                    r.deadline.valid(now(), standby::awake()),
                    "stale activation",
                )
            }
            Kind::Quiet(q) => check(
                standalone::startup_ready()? == q.route && read_quiet(0)? == q.before,
                "startup route changed",
            ),
        }
    }
    fn audit(&self, c: &Candidate) -> Result<String> {
        compatible()?;
        self.verify(c)?;
        let since = now();
        insert(false)?;
        let events = log(since)?;
        match &c.0 {
            Kind::Quiet(Waiting {
                before:
                    Quiet {
                        state: Idle::Pcm(slot),
                        ..
                    },
                ..
            }) => diagnostic_slot(&events, true, *slot),
            Kind::Stream(r) => idle::rejected_proof(
                &events,
                r.proof.slot,
                r.proof.sig.code,
                r.proof.request.is_some_and(|req| req.pcm_stop.is_some()),
            ),
            _ => idle::proof(&events),
        }
    }
    fn run(
        &self,
        c: &Candidate,
        original: &str,
        work: impl FnOnce(u64) -> Result<()>,
    ) -> Result<()> {
        with_release(
            original,
            |id| {
                if let Kind::Quiet(q) = &c.0 {
                    check(
                        read_quiet(id)? == q.before,
                        "startup graph moved during load",
                    )?;
                }
                work(id)
            },
            |id| {
                if self.shutdown.ready() {
                    self.healthy(id)?;
                    idle::health()?;
                    return self.shutdown.confirm(id);
                }
                quiet_release(id)
            },
        )
    }
    fn healthy(&self, id: u64) -> Result<()> {
        check(id != 0 && owner()? == id, "lost launcher ownership")?;
        let c = counters()?;
        crate::device::launcher::syslog::counters(&c);
        check(
            c["mode"] == 7
                && c["selftest_passed"] == 1
                && c["gate_opened_by_us"] == 1
                && c["gate_open"] == 1
                && c["probe_registered"] == 1
                && c["input_probes_registered"] == 2
                && c["hd_probes_registered"] == 2
                && c["mute_registered"] == 1
                && c["app_route"] == 0
                && c["app_overrides"] == 0
                && c["mix_clears"] == 0
                && c["format_changes"] == 0
                && number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0
                && owner()? == id,
            "resident audio health",
        )
    }
    fn standby_ready(&self, id: u64) -> bool {
        cfg!(feature = "event-startup") && self.shutdown.observe(id)
    }
    fn standby_pending(&self) -> bool {
        self.shutdown.phase().is_some()
    }
    fn request_idle(&self, id: u64) -> bool {
        viewer::request_close(id)
            .inspect_err(|e| crate::device::launcher::syslog::reason("viewer_wait", e))
            .is_ok()
    }
    fn can_release(&self, id: u64) -> bool {
        active().is_ok()
            && release_sample(id)
                .inspect_err(|e| crate::device::launcher::syslog::reason("release_wait", e))
                .is_ok()
    }
    fn released(&self) -> Result<()> {
        check(owner()? == 0 && absent()?, "unconfirmed release")?;
        idle::health()
    }
}

// Only the controller can retry the one rejected decoder. Normal startup
// and all later format changes leave decoder selection to LG.
pub(in crate::device) fn resume(tv: &Tv, candidate: &Candidate, id: u64) -> Result<()> {
    let since = now();
    tv.healthy(id)?;
    if let Kind::Stream(r) = &candidate.0 {
        let p = &r.proof;
        Attempt {
            proof: Evidence::Tv(p),
            sig: p.sig,
            id,
            slot: p.slot,
            base: &r.snapshot,
            since,
        }
        .work()?;
    }
    Ok(())
}

#[cfg(feature = "boot-lab")]
pub(in crate::device) fn observe_lab(c: &Candidate, id: u64, g: &mut Guard) -> Result<()> {
    let Kind::Stream(r) = &c.0 else {
        return Err("no lab stream");
    };
    let p = &r.proof;
    report(&json!({"recovered":p.sig.name,"port":p.port,"id":id,"at":now(),"slot":p.slot}))?;
    listen(p, &r.snapshot, id, || {
        g.send("tick")?;
        g.expect("resident", 5000)
    })
}

#[cfg(test)]
mod tests;
