//! Bounded idle HDMI experiment on a fully booted C5. No EDID, model,
//! route or source writes. This must never launch during ordinary startup.
use super::*;
use guard::{armed, armed_guard, await_release, receive, say};

const RESET: &str = "/sys/module/aud/parameters/aud_dsp_reset_count";
// Observed on an unmodified C5 when its empty fourth input was selected.
pub(super) const SELECTED4: &str =
    "91b81df1ea9085f68474ff7f65c173d9b3bdf060c9e7850d8365d3b7dc2fda7d";

fn stock_controls(fourth: &str, controls: &Value) -> bool {
    let secondary = "2c0f7f07150750570600670400";
    let row = |p: u8, sad: &str| {
        json!({
            "ctrlType":2, "inputPort":p, "inputType":"hdmi", "sadb":"835f0000", "sads":sad
        })
    };
    let mut expected = vec![row(2, secondary), row(1, profile::EARLY)];
    match fourth {
        STOCK4 => (),
        SELECTED4 => expected.insert(0, row(4, secondary)),
        _ => return false,
    }
    controls.as_array() == Some(&expected)
}

pub(super) fn health() -> Result<()> {
    let job = command(
        "/bin/systemctl",
        &[
            "show",
            "-p",
            "SubState",
            "-p",
            "ExecMainStatus",
            "firmware_audio.service",
        ],
        2,
    )?;
    check(
        job.lines().any(|s| s == "SubState=exited")
            && job.lines().any(|s| s == "ExecMainStatus=0")
            && number(RESET)? == 0,
        "DSP startup or reset",
    )?;
    let states = command(
        "/bin/systemctl",
        &[
            "is-active",
            "audiooutputd.service",
            "audiod.service",
            "configd.service",
        ],
        2,
    )?;
    check(states.lines().eq(["active"; 3]), "audio services")
}

fn empty_fixture(pins: [u8; 2], menu: &[String; 5]) -> bool {
    // Stock Digital Sound Output is scoped by input. Do not set it to
    // Pass Through to test an empty input, or admit Auto for playback.
    pins == [0, 1] && menu == &["external_arc", "auto", "on", "bitstream", "bitstream"]
}
pub(super) fn stock(allow_empty_input: bool) -> Result<Snapshot> {
    compatible()?;
    health()?;
    let s = Snapshot::capture(true)?;
    check(s.enhanced, "idle trial requires measured eARC setup")?;
    if allow_empty_input && s.front == "4" {
        // This laboratory fixture has no cable on HDMI 4. Interpret LG's
        // selected source in its own context. The entire snapshot, including
        // the inactive ports, must still compare equal after both loads.
        check(
            s.absent && s.owner == 0 && s.model == "TrueHD" && s.db == [DB, FACTORY],
            "empty input configuration",
        )?;
        check(
            empty_fixture(link_pair(4, 2)?, &s.menu),
            "empty input link or sound output",
        )?;
        check(
            s.ports[3] == SELECTED4
                && s.receiver["templates"][3] == "2c0f7f07150750570600670400"
                && stock_controls(&s.ports[3], &s.controls["data"]),
            "empty input EDID",
        )?;
        return Ok(s);
    }
    if s.ports[2] == profile::REDUCED3 {
        // The unmodified startup capture has dynamic rows on 1 and 2.
        // Never republish, or require activating, an unrelated input.
        let mut expected = baseline_links(true);
        expected[2] = profile::REDUCED3;
        let secondary = "2c0f7f07150750570600670400";
        if s.ports[3] == SELECTED4 {
            expected[3] = SELECTED4;
        }
        check(
            s.absent
                && s.owner == 0
                && s.front == "1"
                && s.menu == ORDINARY
                && s.pins == [1, 1]
                && s.display == ["on", "4k"]
                && s.ports == expected
                && s.model == "TrueHD"
                && s.db == [DB, FACTORY]
                && s.receiver["templates"]
                    == json!([profile::EARLY, secondary, secondary, secondary])
                && stock_controls(&s.ports[3], &s.controls["data"]),
            "unexpected initial presentation",
        )?;
    } else {
        s.stock()?;
    }
    Ok(s)
}

fn quiet(f: &Frame, id: u64) -> bool {
    f.owner == id
        && f.hdmi == ["1", "0", "NO_AUDIO", "0", "0", "0"]
        && f.decoders.len() == 2
        && f.decoders.iter().all(|d| d[1] == "0")
        && f.output(true)
        && f.input1 == STOCK1
        && matches!(f.outputs.2[3].as_str(), "PCM" | "Pass-Through")
        && f.outputs.3[1] == "1"
        && f.outputs.3[2] == "0"
        && f.outputs.2[5] == "0"
}

fn summary(f: &Frame) -> Value {
    json!({"hdmi":f.hdmi, "decoders":f.decoders, "arc":f.outputs.2, "earc":f.outputs.3,
        "underflow":f.arc_fields["Underflow"]})
}

fn observe(id: u64, baseline: u64) -> Result<()> {
    let f = Frame::read(1)?;
    check(
        quiet(&f, id) && f.underflow()? == baseline,
        "idle state changed",
    )?;
    check(number(RESET)? == 0, "DSP reset during observation")
}

pub(in crate::device) fn prepare() -> Result<()> {
    let s = stock(false)?;
    arguments()?;
    let f = Frame::read(1)?;
    report(
        &json!({"stock":true, "driver_absent":s.absent, "audio":summary(&f),
       "idle":quiet(&f,0), "model":s.model, "ports":s.ports, "taint":s.taint}),
    )
}

// A stopped decoder may retain its old codec and channel count. Verify both
// hardware start flags independently of their cached labels and procfs.
fn stopped(row: &str) -> bool {
    row.split_once(" started@").is_some_and(|(_, value)| {
        value
            .split_once('=')
            .is_some_and(|(loc, flag)| !loc.is_empty() && flag == "0")
    })
}
// LG's clock read and graph traversal are diagnostics only. An empty list
// (edge=0) is normal without a stream. An invalid list (edge=-1) is not.
fn idle_graph(clock: &str, output: &str) -> bool {
    clock.starts_with("clock3 ready=1 ")
        && ((clock.contains(" enabled=1 ") && clock.contains(" result=0 "))
            || (clock.contains(" enabled=0 ") && clock.contains(" result=-19 ")))
        && output.starts_with("output3 type=3 ")
        && (output.contains(" on=1 edge=1 ") || output.contains(" on=1 edge=0 "))
}
pub(super) fn proof(events: &[String]) -> Result<String> {
    let rows = audit_rows(events)?;
    graph_proof(&rows, None)
}

pub(super) fn rejected_proof(
    events: &[String],
    slot: usize,
    codec: u32,
    after_pcm: bool,
) -> Result<String> {
    let rows = audit_rows(events)?;
    graph_proof(&rows, Some((slot, codec, after_pcm)))
}

// LG may allocate just the renderer belonging to the first open decoder.
// Only a proven failed HDMI start can use this shape. A missing log line
// alone is insufficient. The block table must expressly show a null peer.
fn sole_renderer(rows: &[&str], slot: usize, codec: u32, after_pcm: bool) -> Result<()> {
    check(slot < 2, "invalid renderer index")?;
    let layout = one(rows, "decoded LG layout; ")?;
    let field = |name: &str| -> Result<&str> {
        let mut fields = layout.split_ascii_whitespace().filter_map(|v| {
            let (k, value) = v.split_once('=')?;
            (k == name).then_some(value)
        });
        let ptr = fields.next().ok_or("missing layout field")?;
        check(
            fields.next().is_none()
                && ptr.len() == 16
                && ptr.bytes().all(|b| b.is_ascii_hexdigit()),
            "invalid layout field",
        )?;
        Ok(ptr)
    };
    let present = |name: &str| Ok::<_, &'static str>(field(name)? != "0000000000000000");
    check(
        present("output3")? && present("mixer0")?,
        "missing output graph",
    )?;
    for i in 0..2 {
        let selected = i == slot;
        let prefix = format!("renderer{i} ");
        let count = rows.iter().filter(|r| r.starts_with(&prefix)).count();
        let decoder = one(rows, &format!("hdmi adec{i} codec@"))?;
        check(
            present(&format!("renderer{i}"))? == selected
                && count == usize::from(selected)
                && decoder.contains("=0 open@")
                && decoder.contains(if selected {
                    "=1 started@"
                } else {
                    "=0 started@"
                })
                && stopped(decoder),
            "inconsistent renderer and decoder",
        )?;
    }
    let render = one(rows, &format!("renderer{slot} head="))?;
    // After a failed start, the chosen bypass path and an allocated
    // encoder describe routing, not activity. Either can survive a
    // format change or wake. Validate the stopped hardware above and
    // the output independently, regardless of the last source codec.
    let flag = |name: &str| -> Result<bool> {
        let mut values = render
            .split_ascii_whitespace()
            .filter_map(|s| s.strip_prefix(name));
        match (values.next(), values.next()) {
            (Some("0"), None) => Ok(false),
            (Some("1"), None) => Ok(true),
            _ => Err("invalid renderer flag"),
        }
    };
    let pipeline = flag("bypass-pipeline=")?;
    let pcm = flag("pcm-bypass=")?;
    let encoder = field("encoder3")?;
    let allocated = present("encoder3")?;
    if allocated {
        check(
            encoder != field(&format!("renderer{slot}"))?
                && encoder != field("output3")?
                && encoder != field("mixer0")?,
            "aliased renderer layout",
        )?;
    }
    let clock = one(rows, "clock3 ready=1 enabled=1 arc-callback=1 ")?;
    let output = one(rows, "output3 type=3 codec=0 channels=2 rate=48000 ")?;
    crate::device::launcher::syslog::detail(
        "renderer_audit",
        format_args!(
            "slot={slot} codec_id={codec} after_pcm={} pipeline={} pcm_bypass={} encoder={}",
            u8::from(after_pcm),
            u8::from(pipeline),
            u8::from(pcm),
            u8::from(allocated)
        ),
    );
    check(
        !pcm && clock.contains(" result=0 rate=48000 ") && output.contains(" on=1 edge=1 "),
        "unexpected initial renderer path",
    )
}

fn graph_proof(rows: &[&str], rejected: Option<(usize, u32, bool)>) -> Result<String> {
    check(
        matches!(rejected, None | Some((0 | 1, 48 | 51, _))),
        "invalid rejected stream",
    )?;
    for name in ["hdmi adec0 codec@", "hdmi adec1 codec@"] {
        check(stopped(one(rows, name)?), "decoder active in audit")?;
    }
    if let Some((i, codec, after_pcm)) = rejected.filter(|&(s, _, _)| {
        !rows
            .iter()
            .any(|r| r.starts_with(&format!("renderer{} ", 1 - s)))
    }) {
        sole_renderer(rows, i, codec, after_pcm)?;
    } else {
        for name in ["renderer0 head=", "renderer1 head="] {
            one(rows, name)?;
        }
    }
    let clock = one(rows, "clock3 ").map_err(|_| "idle clock absent")?;
    let output = one(rows, "output3 ").map_err(|_| "idle output absent")?;
    check(idle_graph(clock, output), "idle output graph unavailable")?;
    original_state(rows)
}

// The child owns insertion and removal. It can finish without the laptop
// or the observing process. No request can extend the three-second hold.
pub(in crate::device) fn hold() -> Result<()> {
    let rx = receive(std::io::stdin())?;
    armed(&rx)?;
    let s = stock(true)?;
    let baseline = Frame::read(1)?.underflow()?;
    observe(0, baseline)?;
    sleep(210);
    observe(0, baseline)?;
    let start = now();
    insert(false)?;
    let original = proof(&log(start)?)?;
    check(
        absent()? && s == Snapshot::capture(true)?,
        "idle audit return",
    )?;
    health()?;
    observe(0, baseline)?;
    if s.front == "4" {
        check(
            cable(driver_index(4)?)? == 0,
            "cable connected during audit",
        )?;
    }
    say("audited")?;
    check(
        matches!(rx.try_recv(), Err(std::sync::mpsc::TryRecvError::Empty)),
        "idle cancelled",
    )?;
    with_driver(&original, |id| {
        let t = now();
        check(id != 0, "idle owner")?;
        say("active")?;
        let reason = await_release(&rx, t, t + 3_000_000, 3_000_000);
        check(reason == "release", "idle window ended")
    })?;
    say("removed")
}

fn wait_for_idle() -> Result<Frame> {
    let until = now() + 12_000_000;
    loop {
        let f = Frame::read(1)?;
        if quiet(&f, 0) {
            let baseline = f.underflow()?;
            for _ in 0..3 {
                sleep(160);
                observe(0, baseline)?;
            }
            return Ok(f);
        }
        if now() >= until {
            report(&json!({"skipped":"input not idle", "audio":summary(&f)}))?;
            return Err("HDMI still active or route unavailable");
        }
        sleep(180);
    }
}

pub(in crate::device) fn trial() -> Result<()> {
    let start = now();
    let s = stock(true)?;
    let idle = wait_for_idle()?;
    let underflow = idle.underflow()?;
    report(
        &json!({"idle":summary(&idle),"input":s.front,"stock":true,"model":s.model,
       "menu":s.menu,"display":s.display,"ports":s.ports,"pins":s.pins,
       "control_rows":s.controls["data"],"receiver_templates":s.receiver["templates"]}),
    )?;
    let mut g = armed_guard("--c5-idle-guard")?;
    let armed_at = now();
    let result = (|| {
        g.expect("audited", 14_000)?;
        let audited = now();
        g.expect("active", 11_000)?;
        let begin = now();
        let id = owner()?;
        check(id != 0, "missing resident driver")?;
        for i in 0..6 {
            if i > 0 {
                sleep(180);
            }
            observe(id, underflow)?;
            let c = counters()?;
            check(
                c["selftest_passed"] == 1
                    && c["mode"] == 7
                    && [
                        "input_starts",
                        "input_properties",
                        "calls_matched",
                        "overrides",
                        "hd_status_accepts",
                        "format_changes",
                        "mute_fixes",
                        "mix_clears",
                        "hd_name_fixes",
                        "app_overrides",
                    ]
                    .iter()
                    .all(|key| c[*key] == 0),
                "audio activity during idle hold",
            )?;
        }
        Ok(
            json!({"audited":true, "active":true, "samples":6, "activity":0,
            "audit_and_precheck_us":audited-armed_at, "activation_and_checks_us":begin-audited,
            "observed_us":now()-begin}),
        )
    })();
    let removed = g.finish("removed");
    let clean = absent()? && owner()? == 0 && s == Snapshot::capture(true)?;
    report(
        &json!({"restored":clean,"removed":removed.is_ok(),"observation":result.as_ref().ok(),
                   "error":result.as_ref().err()}),
    )?;
    check(clean, "idle session restoration")?;
    removed?;
    result?;
    observe(0, underflow)?;
    health()?;
    log(start)?;
    report(&json!({"idle_test":"passed","elapsed_us":now()-start}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stale_codec_is_allowed_but_a_clock_or_decoder_is_not() {
        let mut f = Frame {
            begin: 0,
            end: 1,
            owner: 0,
            hdmi: ["1", "0", "NO_AUDIO", "0", "0", "0"].map(str::to_owned),
            decoders: vec![
                ["UNKNOWN", "0", "0", "UNKNOWN", "0", "0"].map(str::to_owned),
                ["HDMI_PORT3", "0", "1", "PCM", "2", "1"].map(str::to_owned),
            ],
            outputs: (
                0,
                ["0", "0", "0", "1", "PCM", "1", "0", "0"].map(str::to_owned),
                ["1", "1", "0", "PCM", "1", "0"].map(str::to_owned),
                ["On", "1", "0"].map(str::to_owned),
            ),
            arc_on: "0".into(),
            arc_fields: json!({"Underflow":"0"}),
            optic_fields: json!({}),
            input1: STOCK1.into(),
            edid: STOCK1.into(),
        };
        assert!(quiet(&f, 0));
        assert!(!quiet(&f, 42));
        for (i, value) in ["0", "1", "PCM", "48000", "5824", "562500"]
            .iter()
            .enumerate()
        {
            let mut altered = f.clone();
            altered.hdmi[i] = value.to_string();
            assert!(!quiet(&altered, 0));
        }
        for i in 0..2 {
            f.decoders[i][1] = "1".into();
            assert!(!quiet(&f, 0));
            f.decoders[i][1] = "0".into();
        }
        f.outputs.3[0] = "Off".into();
        assert!(!quiet(&f, 0));
        f.outputs.3[0] = "On".into();
        f.decoders.pop();
        assert!(!quiet(&f, 0));
    }
    #[test]
    fn auto_is_only_the_disconnected_test_fixture() {
        let mut menu = ORDINARY.map(str::to_owned);
        assert!(!empty_fixture([0, 1], &menu));
        menu[1] = "auto".into();
        assert!(empty_fixture([0, 1], &menu));
        for pins in [[0, 0], [1, 0], [1, 1]] {
            assert!(!empty_fixture(pins, &menu));
        }
        menu[0] = "tv_speaker".into();
        assert!(!empty_fixture([0, 1], &menu));
    }
    #[test]
    fn fourth_input_activation_must_match_the_stock_offer() {
        let mut selected = json!([
            {"ctrlType":2,"inputPort":4,"inputType":"hdmi","sadb":"835f0000","sads":"2c0f7f07150750570600670400"},
            {"ctrlType":2,"inputPort":2,"inputType":"hdmi","sadb":"835f0000","sads":"2c0f7f07150750570600670400"},
            {"ctrlType":2,"inputPort":1,"inputType":"hdmi","sadb":"835f0000","sads":"2c0f7f07150750570600675400"}
        ]);
        assert!(stock_controls(SELECTED4, &selected));
        assert!(!stock_controls(STOCK4, &selected));
        assert!(!stock_controls("unknown", &selected));
        selected[0]["sads"] = json!(profile::EARLY);
        assert!(!stock_controls(SELECTED4, &selected));
        selected.as_array_mut().unwrap().remove(0);
        assert!(stock_controls(STOCK4, &selected));
        assert!(!stock_controls(SELECTED4, &selected));
    }
    #[test]
    fn idle_requires_an_intact_output_graph() {
        let clock = "clock3 ready=1 enabled=1 arc-callback=1 result=0 rate=48000 ";
        let output = "output3 type=3 codec=0 on=1 edge=0 source=";
        assert!(idle_graph(clock, output));
        assert!(idle_graph(
            "clock3 ready=1 enabled=0 arc-callback=1 result=-19 rate=0 ",
            output
        ));
        assert!(!idle_graph(&clock.replace("ready=1", "ready=0"), output));
        assert!(!idle_graph(
            &clock.replace("result=0", "result=-19"),
            output
        ));
        assert!(!idle_graph(clock, &output.replace("edge=0", "edge=-1")));
        assert!(!idle_graph(clock, &output.replace("on=1", "on=0")));
    }
    #[test]
    fn lone_renderer_needs_a_proven_rejection_and_an_explicit_null_peer() {
        for slot in 0..=1 {
            let peer = 1 - slot;
            let report = format!("decoded LG layout; renderer{peer}=0000000000000000 renderer{slot}=0000000000000001 output3=0000000000000002 encoder3=0000000000000000 mixer0=0000000000000003\n\
                hdmi adec{peer} codec@x=0 open@y=0 started@z=0\n\
                hdmi adec{slot} codec@x=0 open@y=1 started@z=0\n\
                renderer{slot} head=a main=b srcbin=c bypass-pipeline=0 pcm-bypass=0\n\
                clock3 ready=1 enabled=1 arc-callback=1 result=0 rate=48000 channels=0 flag=0\n\
                output3 type=3 codec=0 channels=2 rate=48000 acmod=2 flag=0 on=1 edge=1 source=x port=0\n\
                hdmi gate stock(returns 0) addr=x words=original");
            let rows: Vec<_> = report.lines().collect();
            let ma = Some((slot, 51, false));
            let after_pcm = Some((slot, 51, true));
            let core = Some((slot, 48, false));
            let core_report = report.replace("bypass-pipeline=0", "bypass-pipeline=1");
            let core_rows = core_report.lines().collect::<Vec<_>>();
            assert_eq!(graph_proof(&rows, ma).unwrap(), "original");
            assert_eq!(graph_proof(&core_rows, core).unwrap(), "original");
            assert_eq!(graph_proof(&core_rows, ma).unwrap(), "original");
            assert_eq!(graph_proof(&core_rows, after_pcm).unwrap(), "original");
            assert_eq!(graph_proof(&rows, after_pcm).unwrap(), "original");
            for kind in [ma, after_pcm, core, Some((slot, 48, true))] {
                for template in [&report, &core_report] {
                    let allocated =
                        template.replace("encoder3=0000000000000000", "encoder3=0000000000000004");
                    for capture in [template, &allocated] {
                        let audit = |s: &str| graph_proof(&s.lines().collect::<Vec<_>>(), kind);
                        assert_eq!(audit(capture).unwrap(), "original");
                        for bad in [
                            capture.replace("pcm-bypass=0", "pcm-bypass=1"),
                            capture.replace("pcm-bypass=0", "pcm-bypass=1 pcm-bypass=0"),
                            capture.replace("started@z=0", "started@z=1"),
                            capture.replace("rate=48000", "rate=192000"),
                            capture.replace("edge=1", "edge=0"),
                            capture.replace("channels=2", "channels=8"),
                        ] {
                            assert!(audit(&bad).is_err());
                        }
                    }
                }
            }
            for bad in [
                core_report.replace("encoder3=0000000000000000", "encoder3=0000000000000001"),
                core_report.replace("pcm-bypass=0", "pcm-bypass=1"),
                core_report.replace("bypass-pipeline=1", "bypass-pipeline=2"),
                core_report.replace("started@z=0", "started@z=1"),
            ] {
                assert!(graph_proof(&bad.lines().collect::<Vec<_>>(), after_pcm).is_err());
            }
            assert!(graph_proof(
                &core_report
                    .replace("pcm-bypass=0", "pcm-bypass=1")
                    .lines()
                    .collect::<Vec<_>>(),
                core
            )
            .is_err());
            for other in [
                None,
                Some((peer, 51, false)),
                Some((2, 51, false)),
                Some((slot, 0, false)),
            ] {
                assert!(graph_proof(&rows, other).is_err());
            }
            assert!(graph_proof(&rows[1..], ma).is_err());
            for bad in [
                format!("{report}\n{}", rows[0]),
                format!("{report}\n{}", rows[3]),
                report.replace("0000000000000000", "0000000000000004"),
                report.replace("0000000000000001", "0000000000000000"),
                report.replace("0000000000000001", "invalid"),
                report.replace("0000000000000002", "0000000000000000"),
                report.replace("open@y=0", "open@y=1"),
                report.replace("open@y=1", "open@y=0"),
                report.replace("started@z=0", "started@z=1"),
                report.replace("pcm-bypass=0", "pcm-bypass=1"),
                report.replace("edge=1", "edge=0"),
                report.replace("result=0", "result=-19"),
            ] {
                assert!(
                    graph_proof(&bad.lines().collect::<Vec<_>>(), ma).is_err(),
                    "{bad}"
                );
            }
        }
    }
    #[test]
    fn require_explicit_hardware_stop() {
        assert!(stopped("slot open@x=1 started@y=0"));
        for x in [
            "slot open@x=0",
            "slot started@=0",
            "slot started@y=1",
            "slot started@y=10",
        ] {
            assert!(!stopped(x));
        }
    }
}
