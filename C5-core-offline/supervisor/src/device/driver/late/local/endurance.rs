//! Two verified dwell intervals under one supervisor, driver and pair of
//! local watchdogs. The external player only follows completed intervals.
use super::*;
use crate::device::live::Engine;
const WINDOW: u64 = 1_200_000_000;
pub(super) const DRIVER_LIMIT: u64 = 2 * WINDOW + 150_000_000;
pub(super) const MODEL_LIMIT: u64 = DRIVER_LIMIT + 150_000_000;
const MAX_GAP: u64 = 3_500_000;

struct Continuity {
    start: u64,
    last: u64,
    link: Link,
    underflow: u64,
    samples: u64,
    max_gap: u64,
}
impl Continuity {
    fn begin(at: u64, link: Link, underflow: u64) -> Self {
        Self {
            start: at,
            last: at,
            link,
            underflow,
            samples: 1,
            max_gap: 0,
        }
    }
    fn update(&mut self, at: u64, new: Link, underflow: u64, window: u64) -> Result<bool> {
        let gap = at.checked_sub(self.last).ok_or("reversed dwell time")?;
        check((1..=MAX_GAP).contains(&gap), "gap in monitoring")?;
        check(
            self.underflow == underflow,
            "output underflow during playback",
        )?;
        check(
            new.generation == self.link.generation
                && new.audio > self.link.audio
                && new.video > self.link.video,
            "stalled or changed HDMI transport",
        )?;
        self.max_gap = self.max_gap.max(gap);
        self.samples += 1;
        self.last = at;
        self.link = new;
        Ok(at - self.start >= window)
    }
}
fn resources() -> Result<Value> {
    let status = text("/proc/self/status")?;
    let item = |name: &str| -> Result<u64> {
        status
            .lines()
            .find_map(|l| {
                l.strip_prefix(name)?
                    .split_whitespace()
                    .next()?
                    .parse()
                    .ok()
            })
            .ok_or("missing process counter")
    };
    let stat = text("/proc/self/stat")?;
    let mut cols = stat
        .rsplit_once(") ")
        .ok_or("process status")?
        .1
        .split_whitespace()
        .skip(11);
    let mut ticks = || {
        cols.next()
            .and_then(|v| v.parse::<u64>().ok())
            .ok_or("process time")
    };
    Ok(
        json!({"rss_kb":item("VmRSS:")?,"peak_kb":item("VmHWM:")?,"threads":item("Threads:")?,"cpu_ticks":ticks()?+ticks()?}),
    )
}
fn frame_slot(e: &Engine<'_>, port: usize, f: &Frame, sig: Signal) -> Option<usize> {
    let slot = slot_for(f, e.base, port, e.id, sig)?;
    (f.decoders[slot][1..3] == ["1", "0"] && f.outputs.2[3] == "Pass-Through").then_some(slot)
}
fn dwell(e: &mut Engine<'_>, port: usize, sig: Signal, slot: usize, window: u64) -> Result<()> {
    session(e.base, port, e.id)?;
    let stats = e.stats()?;
    let n = stats["hd_status_accepts"];
    check(
        n > 0 && stats["calls_matched"] >= n && info(slot, port)?[1..3] == [1, sig.code],
        "unconfirmed playback",
    )?;
    let f = Frame::read(port)?;
    check(
        frame_slot(e, port, &f, sig) == Some(slot),
        "stream not locked",
    )?;
    let link = Link::read(port)?;
    let mut run = Continuity::begin(now(), link, f.underflow()?);
    let mut next_context = run.start + 7_000_000;
    let mut next_report = run.start + 15_000_000;
    let mut checked = run.start;
    report(
        &json!({"interval_start":sig.name,"slot":slot,"port":port,"rate":sig.rate,"at":run.start,"owner":e.id,
        "underflow":run.underflow,"stats":stats,"resources":resources()?}),
    )?;
    loop {
        sleep(330);
        let f = Frame::read(port)?;
        let c = e.stats()?;
        let at = now();
        if frame_slot(e, port, &f, sig) != Some(slot)
            || [
                "input_starts",
                "hd_status_accepts",
                "calls_matched",
                "mute_fixes",
                "hd_name_fixes",
            ]
            .iter()
            .any(|k| stats[*k] != c[*k])
        {
            report(
                &json!({"interrupted":sig.name,"at":at,"hdmi":f.hdmi,"decoders":f.decoders,
                "earc":f.outputs.2,"stats":c,"elapsed":at-run.start}),
            )?;
            return Err("stream or driver changed");
        }
        let done = run.update(at, Link::read(port)?, f.underflow()?, window)?;
        if at >= next_context || done {
            session(e.base, port, e.id)?;
            idle::health()?;
            let rows = log(checked)?;
            check(
                !rows
                    .iter()
                    .any(|l| l.contains("hd status codec=") && l.ends_with(": accepted")),
                "additional status during playback",
            )?;
            checked = at;
            next_context = at + 7_000_000;
        }
        e.beat()?;
        if at >= next_report || done {
            report(
                &json!({"dwell":sig.name,"at":at,"owner":e.id,"elapsed_us":at-run.start,"samples":run.samples,
                "gap_us":run.max_gap,"underflow":run.underflow,"audio_info":run.link.audio-link.audio,
                "video_info":run.link.video-link.video,"resources":resources()?}),
            )?;
            next_report = at + 15_000_000;
        }
        if done {
            return report(
                &json!({"interval_done":sig.name,"elapsed_us":at-run.start,"at":now(),"owner":e.id,"stats":c}),
            );
        }
    }
}

fn next_format(e: &mut Engine<'_>, port: usize, sig: Signal) -> Result<usize> {
    let start = now();
    let old = e.stats()?;
    let mut last = None;
    let mut ready = None;
    while now() - start < 28_000_000 {
        let f = Frame::read(port)?;
        let c = e.stats()?;
        check(
            f.owner == e.id
                && f.edid == e.base.ports[port - 1]
                && f.input1 == e.base.ports[0]
                && f.output(true)
                && c["hd_status_accepts"] <= old["hd_status_accepts"] + 2
                && c["input_starts"] <= old["input_starts"] + 4,
            "transition outside scope",
        )?;
        if last.as_ref() != Some(&f.hdmi[2]) {
            report(
                &json!({"transition":f.hdmi,"at":now(),"starts":c["input_starts"],"accepts":c["hd_status_accepts"]}),
            )?;
            last = Some(f.hdmi[2].clone());
        }
        if let Some(slot) = frame_slot(e, port, &f, sig) {
            let candidate = (slot, c["hd_status_accepts"], f.underflow()?);
            let (key, since) = *ready.get_or_insert((candidate, now()));
            if candidate != key {
                ready = None;
            } else if now() - since >= 1_400_000 && candidate.1 > old["hd_status_accepts"] {
                let lines = log(start)?;
                let cb = crate::output::verify(&lines, start, now(), sig.name, slot, true)?;
                check(
                    c["calls_matched"] > old["calls_matched"]
                        && c["input_starts"] > old["input_starts"],
                    "missing new bypass",
                )?;
                report(
                    &json!({"native_lock":sig.name,"at":now(),"slot":slot,"callback":cb,"owner":e.id}),
                )?;
                return Ok(slot);
            }
        } else {
            ready = None;
        }
        e.beat()?;
        sleep(140)
    }
    Err("no resident acquisition")
}

pub(super) fn monitor(e: &mut Engine<'_>, p: &Proof, short: bool) -> Result<()> {
    let port = p.port;
    let window = if short { 6_000_000 } else { WINDOW };
    let other = signal(p.sig.code == 48);
    dwell(e, port, p.sig, p.slot, window)?;
    let slot = next_format(e, port, other)?;
    dwell(e, port, other, slot, window)?;
    let start = now();
    while now() - start < 14_000_000 {
        let f = Frame::read(port)?;
        check(
            f.owner == e.id && f.edid == e.base.ports[port - 1],
            "release input",
        )?;
        if matches!(f.hdmi[2].as_str(), "PCM" | "NO_AUDIO") {
            return report(
                &json!({"residence_complete":true,"at":now(),"owner":e.id,"resources":resources()?}),
            );
        }
        e.beat()?;
        sleep(140)
    }
    Err("test source did not finish")
}

#[cfg(test)]
mod tests {
    use super::*;
    fn link(k: u64) -> Link {
        Link {
            audio: k,
            video: 3 * k,
            generation: [0; 4],
        }
    }
    #[test]
    fn credit_exactly_two_independent_windows() {
        let mut t = 3_000_000;
        for _ in 0..2 {
            let mut run = Continuity::begin(t, link(1), 7);
            for i in 1..=1200 {
                t += 1_000_000;
                assert_eq!(run.update(t, link(i + 1), 7, WINDOW), Ok(i == 1200));
            }
            t += 10_000_000;
        }
    }
    #[test]
    fn reject_gaps_stalls_relocks_and_underflow() {
        for (t, x, u) in [
            (90, link(3), 8),
            (100, link(3), 8),
            (MAX_GAP + 101, link(3), 8),
            (300_000, link(2), 8),
            (
                300_000,
                Link {
                    audio: 1,
                    ..link(3)
                },
                8,
            ),
            (
                300_000,
                Link {
                    generation: [1; 4],
                    ..link(3)
                },
                8,
            ),
            (300_000, link(3), 9),
        ] {
            let mut run = Continuity::begin(100, link(2), 8);
            assert!(run.update(t, x, u, WINDOW).is_err());
            assert_eq!(run.samples, 1);
        }
    }
}
