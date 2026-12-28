//! One-shot hardware operations shared by manual Enable, repair and Disable.
//! No scheduler, listener, boot hook or standby policy lives here.
use super::*;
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
        "manager" if !release || id != 0 => Ok((1, false)),
        "1" | "2" | "3" | "4" => Ok(((front.as_bytes()[0] - b'0') as usize, true)),
        _ => Err("no stable foreground"),
    }
}
fn release_sample(id: u64) -> Result<Quiet> {
    check(id != 0, "missing owner for release")?;
    quiet_sample(id, true)
}
// Only the worker with the original gate words can remove the instance.
// The UI must not reintroduce the playback checks the worker bypasses.
pub(in crate::device) fn release_progress() -> &'static str {
    let id = match owner() {
        Ok(0) => return "restoring",
        Ok(id) => id,
        Err(_) => return "unconfirmed",
    };
    if active().is_err() {
        return "power";
    }
    match removal_ready(id) {
        Ok(()) => "releasing",
        Err("driver busy") => "referenced",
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

struct Rejected {
    snapshot: Snapshot,
    proof: Proof,
}
fn active() -> Result<()> {
    let state = luna("power", json!({}))?;
    check(
        state["state"] == "Active" && state.get("processing").is_none(),
        "power transition",
    )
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

// The resident driver handles future requests. An optional retry is a
// separate operation on a specific, verifiably rejected HDMI decoder.
fn recovery(events: &[String]) -> Result<Option<Rejected>> {
    let Some(sig) = first::hint(&Frame::input()?) else {
        return Ok(None);
    };
    let s = Snapshot::capture(true)?;
    let p = Proof::read(&s, 0, true)?;
    check(p.sig.code == sig.code, "changed format")?;
    p.context(&s, 0)?;
    idle::rejected_proof(
        events,
        p.slot,
        p.sig.code,
        p.request.is_some_and(|r| r.pcm_stop.is_some()),
    )?;
    p.advancing(&s, 0, || p.context(&s, 0))?;
    p.check_stopped(&s)?;
    p.fresh(&s)?;
    Ok(Some(Rejected {
        snapshot: s,
        proof: p,
    }))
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
    Err("busy audio route")
}

// Inspect the same pinned layout and original gate for every format.
// A decoder may already be open or started. Neither flag authorizes
// touching playback. Only recovery() may authorize that extra operation.
fn resident_audit(events: &[String]) -> Result<String> {
    let rows = audit_rows(events)?;
    for name in ["hdmi adec0 codec@", "hdmi adec1 codec@"] {
        let line = one(&rows, name)?;
        let (open, started) = line.split_once(" started@").ok_or("decoder flags")?;
        let bit = |s: &str| match s.rsplit_once('=') {
            Some((_, "1")) => Ok(true),
            Some((_, "0")) => Ok(false),
            _ => Err("decoder flag"),
        };
        let open = bit(open.split_once(" open@").ok_or("decoder open")?.1)?;
        check(!bit(started)? || open, "inconsistent decoder flags")?;
    }
    let out = one(&rows, "output3 type=3 ")?;
    check(
        out.contains(" edge=0 ") || out.contains(" edge=1 "),
        "invalid output graph",
    )?;
    one(&rows, "clock3 ready=1 ")?;
    original_state(&rows)
}
fn audit() -> Result<Vec<String>> {
    compatible()?;
    preconditions()?;
    let since = now();
    insert(false)?;
    log(since)
}
pub(in crate::device) struct Instance {
    pub(in crate::device) id: u64,
    since: u64,
    original: String,
    removal_started: Option<u64>,
    verified: bool,
}

// Explicit Disable and Uninstall are allowed to interrupt playback.
// Only autonomous maintenance needs to find a quiet audio path first.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(in crate::device) enum ReleaseMode {
    Manual,
    Guarded,
}

fn removal_ready(id: u64) -> Result<()> {
    active()?;
    check(id != 0 && owner()? == id, "driver replaced")?;
    check(
        text("/sys/module/earc_route/initstate")?.trim() == "live",
        "driver changing",
    )?;
    check(
        number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0,
        "DSP reset",
    )?;
    check(number("/sys/module/earc_route/refcnt")? == 0, "driver busy")?;
    check(owner()? == id, "driver replaced at release")
}

fn retire(
    mode: ReleaseMode,
    quiet: impl FnOnce() -> Result<()>,
    ready: impl FnOnce() -> Result<()>,
    unload: impl FnOnce() -> Result<()>,
) -> Result<()> {
    if mode == ReleaseMode::Guarded {
        quiet()?;
    }
    ready()?;
    unload()
}

impl Instance {
    pub(in crate::device) fn verified(&self) -> bool {
        self.verified
    }
    pub(in crate::device) fn release(&mut self, mode: ReleaseMode) -> Result<()> {
        active()?;
        // A timeout can outlive rmmod. On the next pass, require the same
        // restoration evidence, without submitting a second removal.
        if owner()? == 0 {
            return match self.removal_started {
                Some(begin) => removal_readback(begin, &self.original),
                // An already absent driver has nothing left to remove.
                // Do not block restoration or try to reload it on Disable.
                None => check(absent()?, "module still present"),
            };
        }
        check(owner()? == self.id, "driver replaced")?;
        retire(
            mode,
            || quiet_release(self.id),
            || removal_ready(self.id),
            || {
                crate::device::launcher::syslog::detail(
                    "driver_release",
                    format_args!("manual={}", u8::from(mode == ReleaseMode::Manual)),
                );
                remove_tracked(
                    self.id,
                    self.since,
                    &self.original,
                    &mut self.removal_started,
                )
            },
        )
    }
}

// Retain ownership even if a post-insertion check fails. An unknown instance
// is never taken over, and a stop arriving during the audit vetoes activation.
pub(in crate::device) fn load(
    slot: &mut Option<Instance>,
    allowed: impl Fn() -> bool,
) -> Result<()> {
    check(slot.is_none() && allowed(), "not authorized")?;
    let events = audit()?;
    let original = resident_audit(&events)?;
    let retry = recovery(&events).unwrap_or_else(|e| {
        crate::device::launcher::syslog::reason("decoder_retry_skipped", e);
        None
    });
    preconditions()?;
    check(allowed() && absent()?, "load cancelled")?;
    let since = now();
    insert(true)?;
    let id = owner()?;
    check(id != 0, "unconfirmed driver")?;
    let instance = slot.insert(Instance {
        id,
        since,
        original,
        removal_started: None,
        verified: false,
    });
    validate_resident(since)?;
    check(allowed() && owner()? == id, "owner changed")?;
    if let Some(r) = retry {
        let p = &r.proof;
        Attempt {
            proof: Evidence::Tv(p),
            sig: p.sig,
            id,
            slot: p.slot,
            base: &r.snapshot,
            since: now(),
        }
        .work()?;
    }
    // A live module alone cannot prove recovery of a rejected stream.
    // Keep ownership for safe release even if the attempt failed.
    check(allowed() && owner()? == id, "owner changed")?;
    instance.verified = true;
    Ok(())
}
#[cfg(test)]
mod tests;
