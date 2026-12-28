//! A single pinned audio image handles HDMI return and Optical.
//! Corresponding loader: josippapez/dts_restore_plus 4b960096, webos25/kmod.
//! Nothing accepts an external module name, function, offset or mode number.
use super::*;
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
pub(super) mod idle;
pub(super) mod late;
pub(super) const DRIVER: &str = "earc_route-5.4.ko";
pub(super) const IMAGE: &str = "3781a20533591f38c6e2565b89db7c4bd36d368e19b2c532d1afe850b2b7c438";
// Pinned after the eight stock ELF verifications. Require exact files on this
// single software build instead of assuming a compatible kernel layout.
pub(super) const STOCK: [(&str, &str); 8] = [
    (
        "8733bu.ko",
        "63b92ad4f3dbb04e4e3764e21414992946f8db066e101fe80a1fe01c806f4e59",
    ),
    (
        "88x2cu.ko",
        "293311579ae635228aa48aca0457fa280e59cbf48ad4c22323aad4d6abe70013",
    ),
    (
        "88x2eu.ko",
        "49c5c8c602d15473687b9c7a622231053d8d820edccef78b584cdfbd2d9b75b3",
    ),
    (
        "DVBCIUSB.ko",
        "d5ea3fe3e13e48fac1f80dfde42e92187aaf85ae0fd82761a0d1dc8899a60acf",
    ),
    (
        "a8303.ko",
        "19fd3eaddb1513ead7f54ca5c14258e056e8ce18f55451b54aa6a3c89358e9a9",
    ),
    (
        "a8303jp.ko",
        "5431284694df4d3f87c4aec6c908a27f7db3711f8afc85f519c0ebc98af013ab",
    ),
    (
        "aspectratiodrv.ko",
        "336a705f06d443f77ff7b4a2d469b346c806592c9d8ad3a6d5e961e0c81cbe50",
    ),
    (
        "atsc_dtv_soc.ko",
        "49da97ab8c11851baef6f2b1b377c9871152654cc1d6e5f0e4932e7057cc315d",
    ),
];
const FUNCTIONS: [(&str, bool); 51] = [
    ("audio_hal_earc_set_output_format", true),
    ("audio_hal_earc_set_channel", true),
    ("audio_hal_earc_set_audio_mode", true),
    ("audio_hal_earc_set_mute", true),
    ("bm_connect_block", true),
    ("bm_disconnect_block", true),
    ("bm_get_block_info_by_index", true),
    ("_bm_disconnect_block_locked", true),
    ("aud_clock_update_output", true),
    ("renderer_get_pcm_bypass", true),
    ("renderer_get_uid_pcm_bypass_head", true),
    ("output_set_earc_on", true),
    ("audio_hal_earc_set_on", false),
    ("aimc_send_command", false),
    ("aud_hal_set_arc_sample_rate", false),
    ("_bm_find_block_by_block_info", false),
    ("_bm_get_block_port", false),
    ("_bm_connect_block_locked", false),
    ("mutex_lock", false),
    ("mutex_unlock", false),
    ("aud_hal_dts_supported", true),
    ("_set_output", true),
    ("_cb_output_status", true),
    ("alsa_decoder_codec", true),
    ("alsa_decoder_start", true),
    ("input_get_hdmi_codec", true),
    ("input_set_hdmi", true),
    ("aimc_set_property", true),
    ("KDRV_HDMI21_HAL_Rx_GetAudioInfo", false),
    ("input_drop_data", true),
    ("aimc_register_named_event", false),
    ("aimc_unregister_named_event", false),
    ("register_kernel_break_hook", true),
    ("call_break_hook", true),
    ("unregister_kernel_break_hook", false),
    ("kprobe_breakpoint_handler", false),
    ("kprobe_breakpoint_ss_handler", false),
    ("kretprobe_breakpoint_handler", false),
    ("aarch64_insn_patch_text", false),
    ("register_kprobe", false),
    ("unregister_kprobe", false),
    ("cpus_read_lock", false),
    ("cpus_read_unlock", false),
    ("misc_open", true),
    ("__fput", true),
    ("__vfs_write", true),
    ("vfs_write", true),
    ("misc_register", false),
    ("misc_deregister", false),
    ("sndout_earc_output_type", true),
    ("sndout_mute_input", true),
];
fn gather(path: &Path, items: &mut BTreeMap<String, PathBuf>, level: usize) -> Result<()> {
    check(level < 18, "module tree")?;
    for entry in std::fs::read_dir(path).map_err(|_| "module tree")? {
        let f = entry.map_err(|_| "module entry")?;
        let t = f.file_type().map_err(|_| "module type")?;
        if t.is_dir() {
            gather(&f.path(), items, level + 1)?;
        } else if t.is_file() {
            let name = f.file_name().to_string_lossy().into_owned();
            if STOCK.iter().any(|(k, _)| *k == name) {
                check(items.insert(name, f.path()).is_none(), "ambiguous module")?;
            }
        }
    }
    Ok(())
}
pub(super) fn compatible() -> Result<()> {
    references()?;
    checked_image()
}
pub(super) fn references() -> Result<()> {
    system()?;
    check(absent()?, "prior driver")?;
    let sig = "/sys/module/module/parameters/sig_enforce";
    if Path::new(sig)
        .try_exists()
        .map_err(|_| "signature policy")?
    {
        check(text(sig)?.trim() == "N", "signature policy")?;
    }
    let files = stock_files("5.4.268-329.ptl4tv.5")?;
    for (name, digest) in STOCK {
        let file = files
            .get(name)
            .and_then(|s| s.to_str())
            .ok_or("missing stock reference")?;
        check(
            sha(&raw(file, 16_777_215)?) == digest,
            "changed stock module",
        )?;
    }
    Ok(())
}
pub(super) fn stock_files(release: &str) -> Result<BTreeMap<String, PathBuf>> {
    check(
        release.len() <= 96
            && release.starts_with(|c: char| c.is_ascii_digit())
            && release
                .bytes()
                .all(|c| c.is_ascii_alphanumeric() || b".-_+".contains(&c)),
        "kernel release",
    )?;
    let mut dirs = Vec::new();
    let mut files = BTreeMap::new();
    for base in ["/lib/modules", "/usr/lib/modules"] {
        if let Ok(d) = Path::new(base).join(release).canonicalize() {
            if !dirs.contains(&d) {
                gather(&d, &mut files, 0)?;
                dirs.push(d)
            }
        }
    }
    Ok(files)
}
fn checked_image() -> Result<()> {
    let own = std::env::current_exe().map_err(|_| "location")?;
    let dir = std::env::current_dir().map_err(|_| "directory")?;
    check(
        own == dir.join("c5-supervisor")
            && (dir == Path::new("/var/lib/webosbrew/c5-launcher/bin")
                || (dir.parent() == Some(Path::new("/tmp"))
                    && dir
                        .file_name()
                        .is_some_and(|v| v.to_string_lossy().starts_with("c5-rust.")))),
        "expected temporary directory",
    )?;
    check(
        std::fs::symlink_metadata(DRIVER).is_ok_and(|f| f.is_file())
            && sha(&raw(DRIVER, 2_000_000)?) == IMAGE,
        "wrong audio image",
    )
}
// The publisher's fixed parameter list stays in this process. Never export
// symbols, addresses or unrelated kernel log text to a controller.
fn arguments() -> Result<Vec<String>> {
    let mut functions = BTreeMap::new();
    let mut keys = Vec::<u64>::new();
    let mut needed: Vec<&str> = FUNCTIONS.iter().map(|p| p.0).collect();
    needed.extend(["_stext", "_etext"]);
    let source = std::fs::File::open("/proc/kallsyms").map_err(|_| "LG audio interface")?;
    let mut reader = BufReader::new(source);
    let mut row = String::new();
    loop {
        row.clear();
        if reader.read_line(&mut row).map_err(|_| "LG audio table")? == 0 {
            break;
        }
        let mut p = row.split_whitespace();
        let (Some(hex), Some(kind), Some(name)) = (p.next(), p.next(), p.next()) else {
            continue;
        };
        let core = p.next().is_none();
        let addr = u64::from_str_radix(hex, 16).map_err(|_| "driver interface")?;
        if core {
            keys.push(addr)
        }
        if needed.contains(&name) {
            let executable =
                matches!(kind, "T" | "t") || name == "_etext" && matches!(kind, "D" | "d");
            let value = if core && executable { addr } else { 0 };
            functions
                .entry(name.to_owned())
                .and_modify(|x| *x = 0)
                .or_insert(value);
        }
    }
    keys.sort_unstable();
    let mut out = Vec::new();
    for (i, (name, len)) in [("_stext", false), ("_etext", false)]
        .into_iter()
        .chain(FUNCTIONS)
        .enumerate()
    {
        let addr = functions.get(name).copied().unwrap_or_default();
        if addr == 0 {
            check(i >= 22, "required audio interface unavailable")?;
            continue;
        }
        out.push(format!("fn_{name}={addr:#x}"));
        if len {
            if let Some(after) = keys.get(keys.partition_point(|n| *n <= addr)) {
                out.push(format!("sz_{name}={}", after - addr));
            } else {
                check(i >= 22, "audio layout incomplete")?
            }
        }
    }
    check(out.len() >= 55, "incomplete HDMI interface")?;
    Ok(out)
}
fn insert(active: bool) -> Result<()> {
    checked_image()?;
    let args = arguments()?;
    check(absent()?, "duplicate session")?;
    let p = Command::new("/usr/bin/timeout")
        .args([
            "8",
            "/sbin/insmod",
            DRIVER,
            if active { "mode=7" } else { "mode=0" },
        ])
        .args(args)
        .env_clear()
        .env("LANG", "C")
        .env("LC_ALL", "C")
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .stdin(Stdio::null())
        .output()
        .map_err(|_| "audio loader")?;
    if active {
        check(p.status.success(), "audio driver refused")
    } else {
        check(
            !p.status.success()
                && [p.stdout, p.stderr]
                    .iter()
                    .any(|v| String::from_utf8_lossy(v).contains("Operation canceled"))
                && absent()?,
            "audit did not self-release",
        )
    }
}
pub(super) fn log(start: u64) -> Result<Vec<String>> {
    let d = command("dmesg", &[], 2)?;
    let mut events = Vec::new();
    let mut earlier = false;
    for line in d.lines() {
        let Some(t) = crate::output::stamp(line) else {
            continue;
        };
        if t < start {
            earlier = true;
            continue;
        }
        if [
            "Oops:",
            "Kernel panic",
            "BUG:",
            "Unable to handle kernel",
            "blocked for more than",
        ]
        .iter()
        .any(|k| line.contains(k))
        {
            return Err("kernel health event");
        }
        if line.contains("earc_route: ")
            || line.contains("_cb_output_status")
            || line.contains("eARC Output Format :")
        {
            events.push(line.to_owned());
        }
    }
    check(earlier && events.len() <= 4096, "audio log coverage")?;
    Ok(events)
}
fn driver_rows(events: &[String]) -> Vec<&str> {
    events
        .iter()
        .filter_map(|line| line.split_once("earc_route: ").map(|(_, t)| t.trim()))
        .collect()
}
fn one<'a>(rows: &[&'a str], key: &str) -> Result<&'a str> {
    let mut lines = rows.iter().filter(|s| s.starts_with(key));
    let x = *lines.next().ok_or("missing audio evidence")?;
    check(lines.next().is_none(), "ambiguous audio evidence")?;
    Ok(x)
}
fn audit_rows(events: &[String]) -> Result<Vec<&str>> {
    let rows = driver_rows(events);
    check(
        rows.last() == Some(&"audit complete; unloading")
            && rows.iter().all(|s| {
                ![
                    "refus",
                    "not available",
                    "unreadable",
                    "incomplete",
                    "out of range",
                    "outside",
                    "active",
                    "failed",
                ]
                .iter()
                .any(|n| s.to_lowercase().contains(n))
            }),
        "incomplete diagnostic",
    )?;
    for key in [
        "decoded LG layout; ",
        "hdmi set_output=",
        "hdmi break walk complete ",
        "audit complete; unloading",
    ] {
        one(&rows, key)?;
    }
    check(
        one(&rows, "hdmi adec table=")?.ends_with("stride=96 codec=+20 open=+8 started=+10")
            && one(&rows, "hdmi cb_output_status=")?.contains(" shape=1 ")
            && one(&rows, "hdmi cb_output_status=")?.contains(" bound=4 hd-supported=")
            && one(&rows, "hdmi cb name-load=")?.ends_with("entries=6"),
        "wrong HDMI diagnostic",
    )?;
    Ok(rows)
}
fn diagnostic(events: &[String], enhanced: bool) -> Result<String> {
    diagnostic_slot(events, enhanced, 1)
}
fn diagnostic_slot(events: &[String], enhanced: bool, slot: usize) -> Result<String> {
    check(slot < 2, "invalid diagnostic slot")?;
    let rows = audit_rows(events)?;
    let decoder = one(&rows, &format!("hdmi adec{slot} codec@"))?;
    let clock = one(&rows, "clock3 ready=1 enabled=1 ")?;
    let output = one(&rows, "output3 type=3 codec=0 channels=2 rate=48000 ")?;
    check(
        decoder.contains("=1 open@")
            && decoder.contains("=1 started@")
            && decoder.ends_with("=1")
            && one(&rows, "initial eARC nonpcm=0 rate=48000 channels=2 ")?.contains(" acmod=")
            && clock.contains(" result=0 rate=48000 ")
            && (enhanced || clock.contains("arc-callback=1"))
            && output.contains(if enhanced {
                " on=1 edge=1 "
            } else {
                " on=0 edge=1 "
            }),
        "wrong PCM diagnostic",
    )?;
    original_state(&rows)
}
fn original_state(rows: &[&str]) -> Result<String> {
    let original = one(rows, "hdmi gate stock(returns 0) ")?
        .split_once(" words=")
        .ok_or("stock evidence")?
        .1;
    check(!original.is_empty(), "empty stock evidence")?;
    Ok(original.to_owned())
}
pub(super) fn audit(enhanced: bool) -> Result<String> {
    let f = stable_pcm(enhanced, 0)?;
    compatible()?;
    let g = stable_pcm(enhanced, 0)?;
    check(g.underflow()? == f.underflow()?, "PCM changed at audit")?;
    let start = now();
    insert(false)?;
    let proof = diagnostic(&log(start)?, enhanced)?;
    check(
        absent()? && stable_pcm(enhanced, 0)?.underflow()? == g.underflow()?,
        "audit return",
    )?;
    Ok(proof)
}

fn owned(events: &[String]) -> bool {
    driver_rows(events)
        .iter()
        .filter(|s| s.starts_with("DTS passthrough active "))
        .count()
        == 1
}
fn remove(id: u64, start: u64, words: &str) -> Result<()> {
    remove_tracked(id, start, words, &mut None)
}
fn remove_tracked(id: u64, start: u64, words: &str, attempt: &mut Option<u64>) -> Result<()> {
    check(id != 0 && owner()? == id, "driver owner changed")?;
    let c = counters()?;
    check(
        c["mode"] == 7 && c["gate_opened_by_us"] == 1 && c["app_route"] == 0 && owner()? == id,
        "foreign audio owner",
    )?;
    let begin = now().max(start);
    *attempt = Some(begin);
    command("/sbin/rmmod", &["earc_route"], 4)?;
    removal_readback(begin, words)
}
fn removal_readback(begin: u64, words: &str) -> Result<()> {
    check(absent()?, "removal failed")?;
    let events = log(begin)?;
    restored(&driver_rows(&events), words)
}
fn restored(rows: &[&str], words: &str) -> Result<()> {
    // A final status/name callback can race a manual stop. Ignore only
    // known playback telemetry. Any other gate change or unload is fatal.
    let mut lifecycle = rows.iter().copied().filter(|row| {
        !row.starts_with("hd status codec=")
            && !row.starts_with("hd name codec=")
            && !row.starts_with("decoder 0 subscribed to hdmi_dts_format_changed ")
            && !row.starts_with("decoder 1 subscribed to hdmi_dts_format_changed ")
    });
    check(
        lifecycle.next() == Some(format!("DTS gate restored result=0 words now {words}").as_str())
            && lifecycle.next() == Some("unloaded")
            && lifecycle.next().is_none()
            && rows.last() == Some(&"unloaded"),
        "restoration evidence",
    )
}
pub(super) fn active(
    enhanced: bool,
    original: &str,
    work: impl FnOnce() -> Result<()>,
) -> Result<()> {
    let f = stable_pcm(enhanced, 0)?;
    with_driver(original, |id| {
        check(
            stable_pcm(enhanced, id)?.underflow()? == f.underflow()?,
            "PCM changed on activation",
        )?;
        work()
    })
}
fn validate_loaded(start: u64) -> Result<()> {
    initial_scope(start, false)
}
fn validate_resident(start: u64) -> Result<()> {
    initial_scope(start, true)
}
fn initial_scope(start: u64, resident: bool) -> Result<()> {
    let events = log(start)?;
    check(
        owned(&events)
            && driver_rows(&events)
                .iter()
                .filter(|s| s.contains("self-test result=") && s.ends_with(": ok"))
                .count()
                == 2,
        "driver self tests",
    )?;
    let c = counters()?;
    check(
        c["mode"] == 7
            && c["gate_open"] == 1
            && c["gate_opened_by_us"] == 1
            && c["selftest_passed"] == 1
            && c["probe_registered"] == 1
            && c["input_probes_registered"] == 2
            && c["hd_probes_registered"] == 2
            && c["mute_registered"] == 1
            && [
                "app_route",
                "app_overrides",
                "mix_clears",
                "format_changes",
            ]
            .iter()
            .all(|k| c[*k] == 0)
            // A real HDMI callback can occur between insertion and readback.
            // Only the controlled lab trials require zero playback events.
            && (resident || [
                "input_starts",
                "input_properties",
                "overrides",
                "calls_matched",
                "hd_status_accepts",
                "mute_fixes",
                "hd_name_fixes",
            ].iter().all(|k| c[*k] == 0)),
        "initial driver scope",
    )?;
    Ok(())
}
fn with_driver(original: &str, work: impl FnOnce(u64) -> Result<()>) -> Result<()> {
    with_release(original, work, |_| Ok(()))
}
// The unattended owner must see a quiet route before attempting removal,
// including on an error path. The bounded labs arrange release separately.
fn with_release(
    original: &str,
    work: impl FnOnce(u64) -> Result<()>,
    quiet: impl FnOnce(u64) -> Result<()>,
) -> Result<()> {
    let start = now();
    let load = insert(true);
    let inserted = load.is_ok();
    let id = owner()?;
    if id == 0 {
        return Err("no driver instance");
    }
    let result = (|| {
        load?;
        validate_loaded(start)?;
        work(id)
    })();
    if !inserted {
        check(owned(&log(start)?), "activation not attributable")?;
    }
    quiet(id)?;
    remove(id, start, original)?;
    result
}
pub(super) fn rehearsal(load: bool) -> Result<()> {
    system()?;
    let s = Snapshot::read()?;
    s.stock()?;
    let a = now();
    if load {
        audit(s.enhanced)?;
    } else {
        compatible()?;
        arguments()?;
    }
    check(
        s == Snapshot::read()? && stable_pcm(s.enhanced, 0)?.pcm(s.enhanced),
        "stock did not return",
    )?;
    report(&json!({"stock":true,"references":8,"audit":load,"elapsed_us":now()-a}))
}
