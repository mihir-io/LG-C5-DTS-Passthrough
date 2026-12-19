//! Listen for one new stream in a validated HDMI session. The caller owns
//! cancellation, the profile lease and the lifetime of the resident driver.
//! There is no source start deadline here. A changed session must re-arm.
use super::*;

const LOOKBACK: u64 = 18_000_000;

pub(super) fn lower_bound(boundary: u64, at: u64) -> u64 {
    boundary.max(at.saturating_sub(LOOKBACK))
}

pub(super) fn hint(input: &[String; 6]) -> Option<Signal> {
    if !Frame::has_clock(input) {
        return None;
    }
    match (input[2].as_str(), input[3].as_str()) {
        ("DTS", "48000") => Some(signal(false)),
        ("DTS_HD", "192000") => Some(signal(true)),
        _ => None,
    }
}

// The kernel log is finite. Keep only a rolling tail within the current
// session. Discard a pending candidate on loss of signal or a format change.
// A failed attempt to prove a candidate performs no writes.
pub(super) struct Window {
    since: u64,
    previous: u64,
    last: Option<u32>,
    first_hint: u64,
    next: u64,
}
impl Window {
    // The event path needs the last real transition, without the log-age
    // floor used by the older listener.
    pub(super) fn boundary(&self) -> u64 {
        self.since
    }

    pub(super) fn new(since: u64) -> Self {
        Self {
            since,
            previous: since,
            last: None,
            first_hint: since,
            next: 0,
        }
    }
    pub(super) fn poll(&mut self, at: u64, input: &[String; 6]) -> Option<(u32, u64)> {
        let code = hint(input).map(|s| s.code);
        if code != self.last {
            self.since = self.since.max(self.previous);
            self.last = code;
            self.first_hint = at;
            self.next = 0;
        }
        self.previous = at;
        let Some(code) = code else {
            self.since = self.since.max(at);
            return None;
        };
        if at < self.next {
            return None;
        }
        // LG can update the HDMI label just before reporting the rejection.
        // Check again on the next sample, then back off on an unprovable hint.
        self.next = at.saturating_add(if at.saturating_sub(self.first_hint) < 1_000_000 {
            100_000
        } else {
            1_000_000
        });
        Some((code, lower_bound(self.since, at)))
    }
}

pub(super) fn wait(
    s: &Snapshot,
    after: u64,
    mut lease: impl FnMut(u64) -> Result<()>,
) -> Result<Proof> {
    let port = selected(s)?;
    let mut window = Window::new(after);
    let mut last = None;
    let mut next_check = after;
    loop {
        let at = now();
        lease(at)?;
        // The normal PCM and Dolby paths only need one small status read.
        // A hint never authorizes insertion or an ALSA operation.
        let input = Frame::input()?;
        let state = (input[2].clone(), input[3].clone());
        if last.as_ref() != Some(&state) {
            report(&json!({"input":state,"at":at,"port":port}))?;
            last = Some(state);
        }
        if let Some((code, floor)) = window.poll(at, &input) {
            if let Ok(p) = Proof::detect(s, floor) {
                check(p.sig.code == code, "codec changed while listening")?;
                report(
                    &json!({"candidate":p.sig.name,"slot":p.slot,"at":now(),"rejected":p.rejected,"window_start":floor}),
                )?;
                // A positive, independently repeated transport measurement
                // replaces a blind delay. No polling resumes after handoff.
                p.progress(s, 0, "pending")?;
                p.check_stopped(s)?;
                lease(now())?;
                return Ok(p);
            }
        }
        if at >= next_check {
            check(
                owner()? == 0
                    && absent()?
                    && foreground()? == s.front
                    && services()? == s.services
                    && menu()? == s.menu
                    && model()? == s.model
                    && ports()? == s.ports
                    && empty_unchanged(s)?,
                "listener session changed",
            )?;
            next_check = now() + 4_000_000;
        }
        sleep(100);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn input(codec: &str, rate: &str) -> [String; 6] {
        ["1", "1", codec, rate, "5824", "562500"].map(String::from)
    }
    #[test]
    fn only_clocked_dts_is_a_hint() {
        for (name, rate) in [
            ("PCM", "48000"),
            ("NO_AUDIO", "0"),
            ("AC3", "48000"),
            ("TRUEHD", "192000"),
            ("DTS", "192000"),
            ("DTS_HD", "48000"),
            ("", "48000"),
        ] {
            assert!(hint(&input(name, rate)).is_none());
        }
        for n in [0, 1, 4, 5] {
            let mut a = input("DTS", "48000");
            a[n] = "0".into();
            assert!(hint(&a).is_none());
        }
    }
    #[test]
    fn previous_format_cannot_supply_evidence_for_a_new_one() {
        let mut w = Window::new(1_000_000);
        let core = input("DTS", "48000");
        let hd = input("DTS_HD", "192000");
        assert_eq!(w.poll(2_000_000, &core), Some((48, 1_000_000)));
        assert_eq!(w.poll(2_050_000, &core), None);
        assert_eq!(w.poll(2_100_000, &hd), Some((51, 2_050_000)));
        assert_eq!(w.poll(2_200_000, &core), Some((48, 2_100_000)));
        assert_eq!(w.poll(2_300_000, &input("NO_AUDIO", "0")), None);
        assert_eq!(w.poll(2_400_000, &hd), Some((51, 2_300_000)));
    }
    #[test]
    fn long_idle_and_finite_kernel_history() {
        let at = 21_600_000_000;
        for (name, rate, code) in [("DTS", "48000", 48), ("DTS_HD", "192000", 51)] {
            let log=format!("[21565.000000] unrelated\n[21599.200010] (3163:9369) alsa_decoder_codec codec {code} ({name}) is not supported\n[21599.200070] (3163:9369) alsa_decoder_start codec is not set, index 1 .");
            let mut w = Window::new(1_000_000);
            let event = |start| rejection_time(&log, start, at, 3163, 1, code);
            assert_eq!(event(w.since), None);
            let (id, from) = w.poll(at, &input(name, rate)).unwrap();
            assert_eq!(id, code);
            assert_eq!(event(from), Some(21_599_200_070));
            assert_eq!(event(lower_bound(at - 10, at)), None);
            assert_eq!(event(at - 36_000_000), None);
            assert!(w.poll(at + 50_000, &input(name, rate)).is_none());
            assert!(w.poll(at + 100_000, &input(name, rate)).is_some());
            assert!(w.poll(at + 200_000, &input("PCM", "48000")).is_none());
            let (_, new) = w.poll(at + 300_000, &input(name, rate)).unwrap();
            assert!(new > at);
            assert_eq!(rejection_time(&log, new, at + 300_000, 3163, 1, code), None);
        }
        assert_eq!(lower_bound(0, 100), 0);
    }
}
