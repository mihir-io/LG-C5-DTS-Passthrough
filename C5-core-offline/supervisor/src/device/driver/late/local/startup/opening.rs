//! One local observation per process, before staging or auditing the driver.
//! A slow audit cannot make an old event new, restart this clock or carry
//! evidence into another audio session.
use super::*;

const ACTIVATION_LIMIT: u64 = 18_000_000;
const CHECK_BUDGET: u64 = 5_000_000;

// During boot the kernel can discard the first few seconds of the generic
// 18 s history. Require coverage of every failure still eligible at the
// first observation, plus the entire preceding codec-to-Start interval.
pub(super) fn history(boundary: u64, seen: u64) -> u64 {
    boundary.max(seen.saturating_sub(FRESH + evidence::PAIR_INTERVAL))
}

pub(super) struct Opening {
    seen: u64,
    awake: u64,
    rejected: u64,
    request: Option<continuity::Request>,
    services: Value,
    port: usize,
    slot: usize,
    frame: Frame,
    link: Link,
}

impl Opening {
    pub(super) fn rejected_at(&self) -> u64 {
        self.rejected
    }

    pub(super) fn capture() -> Result<Self> {
        system()?;
        let hint = first::hint(&Frame::input()?).ok_or("no initial DTS")?;
        let port = foreground()?.parse::<usize>().map_err(|_| "no input")?;
        driver_index(port)?;
        let services = services()?;
        let link = Link::read(port)?;
        let frame = Frame::read(port)?;
        let slot = bound(&frame, port, 0, hint, &frame.edid, &frame.input1)
            .ok_or("unbound initial decoder")?;
        check(stopped(&frame, slot) && absent()?, "initial decoder busy")?;
        let log = command("dmesg", &[], 2)?;
        let seen = now();
        let request = cfg!(feature = "event-startup")
            .then(|| continuity::capture(&log, 0, &services, port, slot, hint.code))
            .transpose()?;
        let rejected = if let Some(req) = request {
            check(req.failed <= seen, "event in future")?;
            req.failed
        } else {
            let t = rejection_time(
                &log,
                history(0, seen),
                seen,
                evidence::service_pid(&services)?,
                slot,
                hint.code,
            )
            .ok_or("missing initial rejection")?;
            check(fresh_at(t, seen), "late first observation")?;
            t
        };
        #[cfg(feature = "boot-lab")]
        {
            eprintln!("initial {}", seen - rejected);
            eprintln!("sample {seen} rejected {rejected}");
        }
        Ok(Self {
            seen,
            awake: standby::awake(),
            rejected,
            request,
            services,
            port,
            slot,
            frame,
            link,
        })
    }

    pub(super) fn history(&self, after: u64) -> u64 {
        history(after, self.seen)
    }

    fn matches(&self, s: &Snapshot, p: &Proof, elapsed: u64) -> bool {
        self.rejected == p.rejected
            && self.request == p.request
            && self.port == p.port
            && self.slot == p.slot
            && self.services == s.services
            && p.binding(&self.frame, s, 0) == Some(self.slot)
            && self.link.generation == p.link.generation
            && [
                p.link.audio.checked_sub(self.link.audio),
                p.link.video.checked_sub(self.link.video),
            ]
            .iter()
            .all(|n| n.is_some_and(|v| (1..=elapsed / 1000 + 12).contains(&v)))
    }
}

fn fresh_at(rejected: u64, at: u64) -> bool {
    at.checked_sub(rejected).is_some_and(|age| age < FRESH)
}

pub(super) struct Deadline {
    // Event-based candidates must prove the same request at every step.
    // They keep the suspend guard without expiring by request age.
    end: Option<u64>,
    anchor: Option<(u64, u64)>,
}

impl Deadline {
    pub(super) fn valid(&self, at: u64, awake: u64) -> bool {
        self.end.is_none_or(|end| at < end)
            && self.anchor.is_none_or(|(seen, running)| {
                at.checked_sub(seen)
                    .zip(awake.checked_sub(running))
                    .is_some_and(|(elapsed, active)| elapsed.abs_diff(active) < 50_000)
            })
    }
}

fn limit(rejected: u64, at: u64, awake: u64, anchor: Option<(u64, u64)>) -> Result<Deadline> {
    // Reserve the remainder of the existing 22 s log bound for the actual
    // retry. Neither process can extend the deadline on a later sample.
    let normal = rejected.saturating_add(FRESH);
    let end = if let Some((seen, _)) = anchor {
        check(fresh_at(rejected, seen), "stale startup")?;
        normal.max(
            rejected
                .saturating_add(ACTIVATION_LIMIT)
                .min(seen.saturating_add(CHECK_BUDGET)),
        )
    } else {
        normal
    };
    let deadline = Deadline {
        end: Some(end),
        anchor,
    };
    check(
        at >= rejected && deadline.valid(at, awake),
        "old decoder event",
    )?;
    Ok(deadline)
}

fn session_guard(
    rejected: u64,
    at: u64,
    awake: u64,
    anchor: Option<(u64, u64)>,
) -> Result<Deadline> {
    let guard = Deadline {
        end: None,
        anchor: Some(anchor.unwrap_or((at, awake))),
    };
    check(
        at >= rejected && guard.valid(at, awake),
        "changed boot session",
    )?;
    Ok(guard)
}

pub(super) fn deadline(
    open: Option<&Opening>,
    s: &Snapshot,
    p: &Proof,
    at: u64,
) -> Result<Deadline> {
    let anchor = match open {
        Some(a) if a.rejected == p.rejected => {
            check(
                a.matches(s, p, at.saturating_sub(a.seen)),
                "changed initial stream",
            )?;
            Some((a.seen, a.awake))
        }
        _ => None,
    };
    let awake = standby::awake();
    if let Some(req) = p.request {
        check(req.failed == p.rejected, "different failed Start")?;
        return session_guard(p.rejected, at, awake, anchor);
    }
    limit(p.rejected, at, awake, anchor)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn event_guard_preserves_suspend_and_clock_checks_on_late_boot() {
        let rejected = 18_675_813;
        let seen = 32_647_396;
        let at = 36_560_555;
        let anchor = Some((seen, seen));
        assert!(limit(rejected, at + 200_000, at + 200_000, anchor).is_err());
        let d = session_guard(rejected, at + 200_000, at + 200_000, anchor).unwrap();
        assert!(d.valid(at + 600_000_000, at + 600_000_000));
        assert!(!d.valid(at + 600_000_000, at + 599_000_000));
        assert!(!d.valid(seen - 1, seen - 1));
        assert!(session_guard(rejected, rejected - 1, rejected - 1, None).is_err());
    }
    #[test]
    fn boot_history_covers_every_eligible_pair_even_after_log_rotation() {
        let seen = 30_990_000;
        let lines = "[13.866491] oldest\n\
                     [18.687823] (3164:3399) alsa_decoder_codec codec 51 (DTS_HD) is not suppported\n\
                     [18.687864] (3164:3399) alsa_decoder_start codec is not setted, index 1 .";
        let floor = history(0, seen);
        let pair = |start| rejection_time(lines, start, seen, 3164, 1, 51);
        assert_eq!(pair(first::lower_bound(0, seen)), None);
        assert_eq!(pair(floor), Some(18_687_864));
        assert_eq!(floor, 16_840_000);
        assert_eq!(pair(history(18_687_853, seen)), None);
        assert_eq!(history(0, 1), 0);
        assert_eq!(history(99, 1), 99);
        let truncated = lines.replace("13.866491", "16.840001");
        assert_eq!(rejection_time(&truncated, floor, seen, 3164, 1, 51), None);
        assert!(!fresh_at(18_687_864, 32_687_864));
    }
    #[test]
    fn boot_rejections_and_profile_change_on_the_c5() {
        // Normalized decoder events from two TrueHD+dts restarts. The job
        // recorded entry, not a full observation. Model earlier log coverage
        // explicitly because the captures retained only audio events.
        let core = "[18.362041] (3172:3386) alsa_decoder_codec codec 48 (DTS) is not suppported\n\
                    [18.362104] (3172:3386) alsa_decoder_start codec is not setted, index 1 .";
        let ma = "[18.814469] (3172:3394) alsa_decoder_codec codec 51 (DTS_HD) is not suppported\n\
                  [18.814511] (3172:3394) alsa_decoder_start codec is not setted, index 1 .";
        for (events, code, entry, failed, remaining) in [
            (core, 48, 30_250_086, 18_362_104, 2_112_018),
            (ma, 51, 30_296_271, 18_814_511, 2_518_240),
        ] {
            let floor = first::lower_bound(0, entry);
            let find = |log: &str| rejection_time(log, floor, entry, 3172, 1, code);
            assert_eq!(find(events), None);
            let t = find(&format!("[1.000000] coverage\n{events}")).unwrap();
            assert_eq!(t, failed);
            assert!(fresh_at(t, entry + remaining - 1));
            assert!(!fresh_at(t, entry + remaining));
        }

        // LG lost core at 31.411292 s, well before the early observation
        // could expire. Its Stop invalidates the pair even on the same port.
        let mut window = first::Window::new(0);
        let dts = ["1", "1", "DTS", "48000", "5184", "468750"].map(String::from);
        let lost = ["1", "0", "NO_AUDIO", "0", "0", "0"].map(String::from);
        assert_eq!(window.poll(30_250_086, &dts).unwrap().0, 48);
        assert_eq!(window.poll(31_411_292, &lost), None);
        let stopped = format!(
            "[1.000000] coverage\n{core}\n[31.486606] (3172:3385) alsa_decoder_stop index 1 ."
        );
        assert!(fresh_at(18_362_104, 31_486_606));
        assert_eq!(
            rejection_time(&stopped, 12_250_086, 31_486_606, 3172, 1, 48),
            None
        );
        let resumed = format!(
            "{stopped}\n[34.675516] (3172:3387) alsa_decoder_codec codec 48 (DTS) is not suppported\n\
             [34.675543] (3172:3387) alsa_decoder_start codec is not setted, index 1 ."
        );
        let (code, floor) = window.poll(34_675_544, &dts).unwrap();
        assert_eq!(floor, 31_411_292);
        assert_eq!(
            rejection_time(&resumed, floor, 34_675_544, 3172, 1, code),
            Some(34_675_543)
        );
    }
    #[test]
    fn measured_boot_gap_allows_checked_work_but_never_a_late_first_sample() {
        let rejected = 18_027_837;
        let seen = 31_060_000;
        let request = seen + 2_819_290;
        for t in [seen, seen + 510_000] {
            let d = limit(rejected, t + 800_000, t + 800_000, Some((t, t))).unwrap();
            assert!(d.valid(request, request));
            assert!(d.valid(rejected + 17_999_999, rejected + 17_999_999));
            assert!(!d.valid(rejected + 18_000_000, rejected + 18_000_000));
            assert!(!d.valid(request, request - 60_000));
            assert!(!d.valid(t - 1, t - 1));
        }
        assert!(limit(rejected, request, request, None).is_err());
        assert!(limit(
            rejected,
            request,
            request,
            Some((rejected + FRESH, rejected + FRESH))
        )
        .is_err());
        assert!(limit(
            rejected,
            request,
            request,
            Some((rejected - 1, rejected - 1))
        )
        .is_err());
    }
    #[test]
    fn no_renewal_or_extra_time_for_regular_tracks() {
        for seen in [1, 8_000_000, 10_000_000, 13_999_999] {
            let d = limit(0, seen, seen, Some((seen, seen))).unwrap();
            let end = (seen + 5_000_000).clamp(FRESH, ACTIVATION_LIMIT);
            assert!(d.valid(end - 1, end - 1));
            assert!(!d.valid(end, end));
        }
        let ordinary = limit(0, 1, 1, None).unwrap();
        assert!(ordinary.valid(FRESH - 1, FRESH - 1));
        assert!(!ordinary.valid(FRESH, FRESH));
    }

    #[test]
    fn earlier_sample_must_bind_the_same_link_and_service_for_both_codecs() {
        for hd in [false, true] {
            let sig = signal(hd);
            let s = Snapshot {
                enhanced: true,
                front: "3".into(),
                menu: ORDINARY.map(String::from),
                display: ["on".into(), "4k".into()],
                pins: [1, 1],
                model: profile::TRIAL.into(),
                db: [DB.into(), profile::CHANGED.into()],
                ports: [
                    STOCK1.into(),
                    "2".into(),
                    profile::NEW3.into(),
                    STOCK4.into(),
                ],
                services: json!("service-a"),
                cache: String::new(),
                controls: Value::Null,
                receiver: json!({"port":2}),
                owner: 0,
                absent: true,
                taint: 0,
            };
            let frame = Frame {
                begin: 1,
                end: 2,
                owner: 0,
                hdmi: ["1", "1", sig.name, sig.rate, "5184", "468750"].map(String::from),
                decoders: vec![
                    ["HDMI_PORT1", "0", "1", "UNKNOWN", "0", "1"].map(String::from),
                    ["HDMI_PORT3", "0", "1", "PCM", "0", "1"].map(String::from),
                ],
                outputs: (
                    1,
                    ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(String::from),
                    ["1", "1", "0", "PCM", "1", "2"].map(String::from),
                    ["On", "1", "2"].map(String::from),
                ),
                arc_on: "0".into(),
                arc_fields: Value::Null,
                optic_fields: Value::Null,
                edid: profile::NEW3.into(),
                input1: STOCK1.into(),
            };
            let link = Link {
                audio: 300,
                video: 500,
                generation: [3, 1, 4, 1],
            };
            let a = Opening {
                seen: 31_060_000,
                awake: 31_060_000,
                rejected: 18_027_837,
                request: None,
                services: s.services.clone(),
                port: 3,
                slot: 0,
                frame,
                link,
            };
            let make_proof = || Proof {
                port: 3,
                slot: 0,
                sig,
                link: Link {
                    audio: 350,
                    video: 550,
                    ..link
                },
                after: 14_000_000,
                rejected: a.rejected,
                request: None,
                n: "5184".into(),
                cts: 468750,
            };
            let make_owner = |ready| {
                let tv = Tv::empty();
                let proof = make_proof();
                let deadline =
                    limit(proof.rejected, ready, ready, Some((a.seen, a.awake))).unwrap();
                let r = Rejected {
                    snapshot: s.clone(),
                    proof,
                    deadline,
                };
                tv.prepared
                    .set(Some((Policy::FirstStream, ready, Box::new(r))));
                tv
            };
            let at = 32_060_000;
            let owner = make_owner(at);
            assert!(owner
                .current(Policy::FirstStream, at + 999_999, at + 999_999)
                .is_some());
            assert!(owner.current(Policy::FirstStream, at, at).is_none());
            for (mode, when, awake) in [
                (Policy::PowerOn, at, at),
                (Policy::FirstStream, at - 1, at - 1),
                (Policy::FirstStream, at + 1_000_000, at + 1_000_000),
                (Policy::FirstStream, at + 600_000, at),
            ] {
                let owner = make_owner(at);
                assert!(owner.current(mode, when, awake).is_none());
                assert!(owner.current(Policy::FirstStream, at, at).is_none());
            }
            let expired = a.rejected + ACTIVATION_LIMIT;
            assert!(make_owner(expired - 100_000)
                .current(Policy::FirstStream, expired, expired)
                .is_none());
            let mut p = make_proof();
            assert!(a.matches(&s, &p, 1_000_000));
            let mut other = s.clone();
            other.services = json!("service-b");
            assert!(!a.matches(&other, &p, 1_000_000));
            for field in ["front", "offer", "receiver"] {
                let mut changed = s.clone();
                match field {
                    "front" => changed.front = "1".into(),
                    "offer" => changed.ports[2] = STOCK3.into(),
                    _ => changed.receiver = json!({"port":3}),
                }
                assert!(!a.matches(&changed, &p, 1_000_000));
            }
            for i in 0..4 {
                p.link.generation[i] += 1;
                assert!(!a.matches(&s, &p, 1_000_000));
                p.link.generation[i] -= 1;
            }
            p.link.audio = link.audio;
            assert!(!a.matches(&s, &p, 1_000_000));
            p.link.audio += 1;
            p.slot = 1;
            assert!(!a.matches(&s, &p, 1_000_000));
            p.slot = 0;
            p.sig = signal(!hd);
            assert!(!a.matches(&s, &p, 1_000_000));
            p.sig = sig;
            p.rejected += 1;
            assert!(!a.matches(&s, &p, 1_000_000));
        }
    }
}
