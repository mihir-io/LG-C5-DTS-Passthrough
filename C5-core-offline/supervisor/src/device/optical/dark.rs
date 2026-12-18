//! Lab observation only. Suppress the optical light using the stock mixer.
//! No HD optical route, forced status, unmute or HD output is added here.
use super::*;

fn light_readback(text: &str, lit: bool) -> bool {
    let mut lines = text.lines().map(str::trim);
    lines.next() == Some("numid=87,iface=MIXER,name='Sndout Optic LightOnOff'")
        && lines.next() == Some("; type=INTEGER,access=rw------,values=1,min=0,max=1,step=0")
        && lines.next() == Some(if lit { ": values=1" } else { ": values=0" })
        && lines.next().is_none()
}
fn light(lit: bool) -> Result<()> {
    let v = command("/usr/bin/amixer", &["-c", "0", "cget", "numid=87"], 2)?;
    check(light_readback(&v, lit), "optical light readback")
}
pub(super) fn off_at_rest(id: u64) -> Result<()> {
    let f = Frame::read(1)?;
    check(
        f.owner == id && f.outputs.1[..3] == ["0", "0", "0"] && menu()? == ORDINARY,
        "optical not idle",
    )?;
    light(false)
}
fn dark(f: &Frame, id: u64, edid: &str) -> bool {
    id != 0
        && f.owner == id
        && f.edid == edid
        && f.outputs.1[..3] == ["1", "1", "0"]
        && f.outputs.2[..3] == ["0", "0", "1"]
        && f.outputs.3[0] == "Off"
        && f.arc_on == "0"
}
// The verified source supplies zeroes while ALSA checks the HDMI carrier.
// They can give LG valid clocks and a provisional PCM label before DTS.
fn priming(codec: &str, rate: &str, hd: bool, elapsed: u64, locked: bool) -> bool {
    !locked
        && elapsed < 2_500_000
        && matches!(codec, "PCM" | "UNKNOWN" | "DEFAULT" | "NO_AUDIO")
        && (matches!(rate, "0" | "48000") || hd && rate == "192000")
}
fn audio(f: &Frame, hd: bool) -> bool {
    f.clocked()
        && if hd {
            f.hdmi[2..4] == ["DTS_HD", "192000"]
        } else {
            f.hdmi[2..4] == ["DTS", "48000"]
        }
}
pub(super) fn measure(t: &mut Trial<'_>, base: &Snapshot, hd: bool) -> Result<()> {
    let rx = guard::receive(std::io::stdin())?;
    off_at_rest(t.id)?;
    t.beat()?;
    select(true)?;
    let start = now();
    loop {
        t.beat()?;
        let f = Frame::read(1)?;
        check(
            f.owner == t.id && foreground()? == "1" && now() - start < 10_000_000,
            "optical selection",
        )?;
        if menu()? == OPTICAL && isolated(&f) && input_owner(&f, 1, "PCM") {
            break;
        }
        sleep(160)
    }
    profile::launch(3)?;
    sleep(2300);
    t.beat()?;
    let f = Frame::read(3)?;
    report(&json!({"initial":f,"controls":controls()?}))?;
    let target = f.edid.clone();
    check(
        f.owner == t.id
            && isolated(&f)
            && !f.clocked()
            && foreground()? == "3"
            && menu()? == OPTICAL
            && pins()? == [1, 1]
            && services()? == base.services
            && model()? == profile::TRIAL
            && database()? == [DB, profile::CHANGED]
            && (target == optical_profile::BROAD[1] || target == profile::NEW3),
        "unexpected optical source profile",
    )?;
    light(true)?;
    command("/usr/bin/amixer", &["-c", "0", "cset", "numid=87", "0"], 2)?;
    light(false)?;
    for _ in 0..5 {
        sleep(170);
        let f = Frame::read(3)?;
        t.beat()?;
        check(
            dark(&f, t.id, &target) && !f.clocked() && t.last["hd_status_accepts"] == 0,
            "optical suppression lost",
        )?;
    }
    check(
        menu()? == OPTICAL && foreground()? == "3" && pins()? == [1, 1],
        "different optical context",
    )?;
    light(false)?;
    let codec = if hd { "DTS_HD" } else { "DTS" };
    let baseline = t.last.clone();
    // After this point use the bounded source window. A real core callback
    // is expected in the positive control and forbidden during setup.
    t.idle_starts = Some(baseline["input_starts"]);
    t.idle_matches = baseline["calls_matched"];
    let at = now();
    report(
        &json!({"request":"source","codec":codec,"target":target,"before":baseline,"suppressed":true}),
    )?;
    let result = (|| {
        check(
            rx.recv_timeout(Duration::from_secs(5)).as_deref() == Ok(codec),
            "no matching source",
        )?;
        let mut last = now();
        let begin = last;
        let mut up = None;
        let mut n = 0;
        loop {
            while let Ok(msg) = rx.try_recv() {
                check(msg == "tick", "source lost")?;
                last = now();
            }
            check(
                now() - last < 1_650_000 && now() - begin < 7_000_000,
                "observation deadline",
            )?;
            let f = Frame::read(3)?;
            check(
                dark(&f, t.id, &target),
                "optical light or ownership changed",
            )?;
            let locked = audio(&f, hd);
            if n % 7 == 0 || !locked {
                report(&json!({"elapsed":now()-at,"frame":f,"stats":counters()?}))?;
            }
            t.beat()?;
            if n % 7 == 0 {
                check(
                    foreground()? == "3" && menu()? == OPTICAL && pins()? == [1, 1],
                    "output selection changed",
                )?;
                light(false)?;
            }
            n += 1;
            if locked {
                let since = *up.get_or_insert(f.end);
                if f.end - since >= 3_600_000 {
                    let events = driver::log(at)?;
                    let lines: Vec<_> = events
                        .iter()
                        .filter(|s| {
                            s.contains("hd status codec=") || s.contains("_cb_output_status")
                        })
                        .collect();
                    report(
                        &json!({"observation_us":f.end-since,"frame":f,"stats":t.last,"events":lines}),
                    )?;
                    if !hd {
                        let slot = f
                            .decoders
                            .iter()
                            .position(|d| d[1] == "1")
                            .ok_or("no core input")?;
                        check(
                            input_owner(&f, 3, "DTS")
                                && f.outputs.1[4] == "Pass-Through"
                                && t.last["hd_status_accepts"] > 0
                                && t.last["calls_matched"] > t.idle_matches,
                            "missing optical control",
                        )?;
                        verify_core(&events, (at, f.end), slot, t.last["hd_status_accepts"])?;
                    }
                    return Ok(());
                }
            } else {
                check(
                    (priming(&f.hdmi[2], &f.hdmi[3], hd, f.end - begin, up.is_some())
                        || (f.hdmi[2] == codec
                            && !f.clocked()
                            && up.is_none()
                            && f.end - begin < 2_500_000))
                        && t.last["hd_status_accepts"] == 0,
                    "input missing or mixed",
                )?;
            }
            sleep(55);
        }
    })();
    report(&json!({"request":"stop"}))?;
    if result.is_err() {
        report(
            &json!({"interrupted":result.err(),"events":driver::log(at).unwrap_or_default(),"stats":counters().ok()}),
        )?;
    }
    let end = now();
    loop {
        check(now() - end < 3_500_000, "missing release")?;
        match rx.recv_timeout(Duration::from_secs(3)).as_deref() {
            Ok("stopped") => break,
            Ok("tick") => (),
            _ => return Err("source not stopped"),
        }
    }
    light(false)?;
    t.beat()?;
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn provisional_pcm_can_never_prove_a_stream() {
        assert!(priming("PCM", "48000", false, 260_000, false));
        assert!(priming("PCM", "192000", true, 260_000, false));
        assert!(!priming("PCM", "192000", false, 260_000, false));
        assert!(!priming("PCM", "48000", false, 260_000, true));
        assert!(!priming("PCM", "48000", true, 2_500_000, false));
        assert!(!priming("DTS", "48000", true, 260_000, false));
    }
    #[test]
    fn light_must_match_device_and_value() {
        let txt="numid=87,iface=MIXER,name='Sndout Optic LightOnOff'\n  ; type=INTEGER,access=rw------,values=1,min=0,max=1,step=0\n  : values=0";
        assert!(light_readback(txt, false));
        assert!(!light_readback(txt, true));
        assert!(!light_readback(&txt.replace("87", "84"), false));
        assert!(!light_readback(
            &txt.replace("values=0", "values=1,0"),
            false
        ));
    }
}
