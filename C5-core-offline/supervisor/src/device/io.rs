//! Only constant LG operations are exposed. No generic commands come from stdin.
use super::*;
use sha2::{Digest, Sha256};
use std::io::{Read, Write};
use std::path::Path;
use std::process::{Command, Stdio};

pub(super) fn sha(b: &[u8]) -> String {
    format!("{:x}", Sha256::digest(b))
}
pub(super) fn raw(path: &str, max: u64) -> Result<Vec<u8>> {
    let mut v = Vec::new();
    std::fs::File::open(path)
        .map_err(|_| "device file unavailable")?
        .take(max + 1)
        .read_to_end(&mut v)
        .map_err(|_| "device read")?;
    check(
        !v.is_empty() && v.len() as u64 <= max,
        "invalid device read length",
    )?;
    Ok(v)
}
pub(super) fn text(path: &str) -> Result<String> {
    String::from_utf8(raw(path, 131072)?).map_err(|_| "non-UTF8 status")
}
pub(super) fn number(path: &str) -> Result<u64> {
    text(path)?
        .trim()
        .parse::<u32>()
        .map(u64::from)
        .map_err(|_| "bad number")
}
pub(super) fn system() -> Result<()> {
    check(
        text("/proc/sys/kernel/osrelease")?.trim() == "5.4.268-329.ptl4tv.5"
            && number("/sys/module/aud/parameters/audio_imc_sync_timeout")? == 5,
        "wrong C5 software",
    )?;
    let build = decode(KERNEL_ID)?;
    check(
        raw("/sys/kernel/notes", 131072)?
            .windows(build.len())
            .any(|v| v == build),
        "different kernel build",
    )?;
    let m = text("/proc/mounts")?;
    let mut mounts = m
        .lines()
        .map(|row| row.split_whitespace().collect::<Vec<_>>())
        .filter(|v| v.get(1) == Some(&"/tmp"));
    let tmp = mounts.next().ok_or("missing tmpfs")?;
    check(
        tmp.get(2) == Some(&"tmpfs")
            && tmp
                .get(3)
                .is_some_and(|s| !s.split(',').any(|f| f == "noexec"))
            && mounts.next().is_none()
            && Path::new("/tmp").canonicalize().ok().as_deref() == Some(Path::new("/tmp")),
        "unexpected temp storage",
    )
}
pub(super) const KERNEL_ID: &str = "516afa55cb3c61ad6c075d288439df6573ad267e";
pub(super) fn decode(s: &str) -> Result<Vec<u8>> {
    check(s.is_ascii() && s.len().is_multiple_of(2), "hex length")?;
    (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16).map_err(|_| "hex digit"))
        .collect()
}
pub(super) fn command(cmd: &str, args: &[&str], timeout: u64) -> Result<String> {
    let p = Command::new("/usr/bin/timeout")
        .arg(timeout.to_string())
        .arg(cmd)
        .args(args)
        .env_clear()
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .env("LANG", "C")
        .stdin(Stdio::null())
        .output()
        .map_err(|_| "LG command unavailable")?;
    check(
        p.status.success() && p.stdout.len() <= 4_194_304,
        "LG command failed",
    )?;
    Ok(String::from_utf8_lossy(&p.stdout).trim().to_owned())
}
pub(super) fn report(j: &Value) -> Result<()> {
    writeln!(std::io::stdout().lock(), "{j}").map_err(|_| "report pipe closed")
}
pub(super) fn luna(op: &str, params: Value) -> Result<Value> {
    let endpoint = match op {
        "identity" => "service.tv.systemproperty/getSystemInfo",
        "power" => "service.tvpower/power/getPowerState",
        "state" => "service.arccontroller/getARCState",
        "info" => "service.arccontroller/getARCEDIDInfo",
        "controls" => "service.extinputs.hdmi/getProperties",
        "model" => "service.config/getConfigs",
        "front" => "applicationManager/getForegroundAppInfo",
        "menu" => "settingsservice/getSystemSettings",
        "choices" => "settingsservice/getSystemSettingValues",
        "publish" => "service.eim/updateEdid",
        "model_set" => "service.config/setConfigs",
        "input" => "applicationManager/launch",
        "running" => "applicationManager/running",
        "close-input" => "applicationManager/closeByAppId",
        "setting" => "settingsservice/setSystemSettings",
        _ => return Err("unsupported LG operation"),
    };
    let args = params.to_string();
    check(
        args.is_ascii() && !args.contains('\'') && args.len() <= 512,
        "bad LG arguments",
    )?;
    // LG's Luna client needs a tty on this firmware. Neither path nor command
    // line can be supplied through the wire protocol.
    let wait = if matches!(op, "menu" | "setting") {
        1600
    } else {
        2300
    };
    let call = format!("/usr/bin/luna-send -w {wait} -n 1 luna://com.webos.{endpoint} '{args}'");
    let read = || {
        command(
            "/usr/bin/script",
            &["-q", "-e", "-c", &call, "/dev/null"],
            4,
        )
    };
    let mut out = read()?;
    if out.is_empty()
        && matches!(
            op,
            "front" | "menu" | "state" | "info" | "controls" | "model"
        )
    {
        sleep(65);
        out = read()?;
    }
    let v: Value = serde_json::from_str(&out).map_err(|_| match op {
        "front" => "foreground read failed",
        "menu" => "settings read failed",
        "input" => "input reply missing",
        _ => "missing LG reply",
    })?;
    check(v["returnValue"] == true, "LG operation declined")?;
    Ok(v)
}
const SERVICES: [&str; 3] = [
    "arccontroller.service",
    "extinput-integration.service",
    "eim.service",
];

// Keep the old snapshot representation. Read all three generations together,
// with explicit identities so order, a partial reply or an alias cannot bind
// a PID to the wrong unit.
fn generations(reply: &str) -> Result<Value> {
    let mut ret = json!({});
    for block in reply.trim().split("\n\n") {
        let field = |key: &str| {
            let mut it = block.lines().filter_map(|line| line.strip_prefix(key));
            let value = it.next().ok_or("missing service field")?;
            check(it.next().is_none(), "duplicate service field")?;
            Ok(value)
        };
        let name = field("Id=")?;
        check(
            SERVICES.contains(&name) && ret.get(name).is_none() && block.lines().count() == 3,
            "unexpected LG service",
        )?;
        let pid = field("MainPID=")?
            .parse::<u32>()
            .map_err(|_| "service PID")?;
        let stamp = field("ActiveEnterTimestampMonotonic=")?
            .parse::<u64>()
            .map_err(|_| "service activation")?;
        check(pid > 1 && stamp > 0, "inactive LG service")?;
        ret[name] = json!(format!(
            "MainPID={pid}\nActiveEnterTimestampMonotonic={stamp}"
        ));
    }
    check(
        SERVICES.iter().all(|name| ret.get(*name).is_some()),
        "incomplete service list",
    )?;
    Ok(ret)
}
pub(super) fn services() -> Result<Value> {
    let mut args = vec![
        "show",
        "-p",
        "Id",
        "-p",
        "MainPID",
        "-p",
        "ActiveEnterTimestampMonotonic",
    ];
    args.extend(SERVICES);
    generations(&command("/bin/systemctl", &args, 3)?)
}

#[test]
fn service_generations_require_one_complete_record_per_unit() {
    let reply = SERVICES
        .into_iter()
        .rev()
        .enumerate()
        .map(|(i, id)| {
            format!(
                "MainPID={}\nId={id}\nActiveEnterTimestampMonotonic=113",
                i + 20
            )
        })
        .collect::<Vec<_>>()
        .join("\n\n");
    let good = generations(&reply).unwrap();
    assert_eq!(
        good[SERVICES[2]],
        "MainPID=20\nActiveEnterTimestampMonotonic=113"
    );
    for bad in [
        reply.replace(SERVICES[1], SERVICES[0]),
        reply.replace("PID=20", "PID=0"),
        reply.replace("=113", "=0"),
        reply.replace("=113", "=113\nMainPID=24"),
        reply.replace("=113", "=113\n"),
        reply.split_once("\n\n").unwrap().0.into(),
        reply.replace(SERVICES[0], "unknown"),
    ] {
        assert!(generations(&bad).is_err());
    }
}
pub(super) fn database() -> Result<[String; 2]> {
    Ok([
        sha(&raw("/var/preferences/configd_db.json", 1999999)?),
        sha(&raw("/var/preferences/configd_factory_db.json", 1999999)?),
    ])
}
pub(super) fn cache() -> Result<String> {
    let path = "/var/lib/eim/edid_other_menu_cache";
    if Path::new(path).try_exists().map_err(|_| "cache access")? {
        Ok(sha(&raw(path, 500000)?))
    } else {
        Ok(String::new())
    }
}
pub(super) fn absent() -> Result<bool> {
    for name in [
        "/sys/module/earc_route",
        "/sys/module/dts_gate",
        "/sys/module/dts_core_route",
        "/sys/module/gh_dts_native",
        "/dev/earc_route",
        "/var/lib/lg-dts-core/enabled",
    ] {
        if Path::new(name).try_exists().map_err(|_| "driver check")? {
            return Ok(false);
        }
    }
    Ok(true)
}
pub(super) fn owner() -> Result<u64> {
    use std::os::unix::fs::MetadataExt;
    match std::fs::metadata("/sys/module/earc_route") {
        Ok(s) if s.is_dir() => Ok(s.ino()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(0),
        _ => Err("driver identity unavailable"),
    }
}
pub(super) fn edid_bytes(s: &str) -> Result<Vec<u8>> {
    let mut v = Vec::with_capacity(512);
    for row in s
        .lines()
        .filter(|line| line.starts_with("[0x") && line.contains("] | [0x"))
    {
        let mut cells = row.split("[0x").skip(1);
        let mut cell = || {
            let x = cells
                .next()
                .and_then(|t| t.split_once(']'))
                .ok_or("EDID column")?
                .0;
            check(x.len() == 2, "EDID cell")?;
            u8::from_str_radix(x, 16).map_err(|_| "EDID hex")
        };
        check(usize::from(cell()?) == v.len() / 16, "EDID row order")?;
        for _ in 0..16 {
            v.push(cell()?);
        }
        check(cells.next().is_none(), "EDID row width")?;
    }
    check(
        v.len() >= 256 && v.starts_with(&[0, 255, 255, 255, 255, 255, 255, 0]),
        "EDID header",
    )?;
    let len = (1 + usize::from(v[126])) * 128;
    check(matches!(len, 256 | 512) && len <= v.len(), "EDID size")?;
    v.truncate(len);
    check(
        v.as_chunks::<128>()
            .0
            .iter()
            .all(|block| block.iter().fold(0u8, |a, b| a.wrapping_add(*b)) == 0),
        "EDID checksum",
    )?;
    Ok(v)
}
pub(super) fn edid(port: usize) -> Result<String> {
    let s = text(&format!("/proc/lg/hdmi20/port{}/edid", driver_index(port)?))?;
    Ok(sha(&edid_bytes(&s)?))
}
pub(super) fn ports() -> Result<[String; 4]> {
    Ok([edid(1)?, edid(2)?, edid(3)?, edid(4)?])
}
pub(super) fn cable(p: u8) -> Result<u8> {
    let bytes = raw(&format!("/proc/lgtv-driver/hdmi_status/hdmi.p{p}"), 131072)?;
    cable_level(&bytes)
}
// The SPD vendor and product fields contain raw HDMI bytes. Require exactly
// one complete ASCII link row without decoding the unrelated SPD payload.
fn cable_level(bytes: &[u8]) -> Result<u8> {
    let mut rows = bytes
        .split(|&b| b == b'\n')
        .map(|r| r.strip_suffix(b"\r").unwrap_or(r))
        .filter_map(|r| r.strip_prefix(b"link_hdmi_5v:"));
    match (rows.next(), rows.next()) {
        (Some(b"1"), None) => Ok(1),
        (Some(b"0"), None) => Ok(0),
        _ => Err("ambiguous cable level"),
    }
}
// The C5 labels its HDMI sockets 1..4 and numbers its driver instances in
// reverse order. Neither identity depends on the attached device.
pub(super) fn driver_index(port: usize) -> Result<u8> {
    check((1..=4).contains(&port), "HDMI socket")?;
    Ok((4 - port) as u8)
}
pub(super) fn link_pair(source: usize, sink: usize) -> Result<[u8; 2]> {
    check(source != sink, "source is the return channel")?;
    let a = driver_index(source)?;
    let b = driver_index(sink)?;
    Ok([cable(a)?, cable(b)?])
}
pub(super) fn pins() -> Result<[u8; 2]> {
    // Reference pair for the historical Fedora / ARC replay contract.
    link_pair(3, 2)
}
pub(super) fn foreground() -> Result<String> {
    let v = luna("front", json!({}))?;
    Ok(match v["appId"].as_str().ok_or("foreground")? {
        "com.webos.app.hdmi1" => "1",
        "com.webos.app.hdmi2" => "2",
        "com.webos.app.hdmi3" => "3",
        "com.webos.app.hdmi4" => "4",
        "com.webos.app.home" => "home",
        "org.c5dts.passthrough" => "manager",
        "" => "transition",
        _ => "other",
    }
    .to_owned())
}
pub(super) fn model() -> Result<String> {
    luna("model", json!({"configNames":["tv.model.edidType"]}))?["configs"]["tv.model.edidType"]
        .as_str()
        .map(str::to_owned)
        .ok_or("model")
}
pub(super) fn controls() -> Result<Value> {
    let mut obj = luna("controls", json!({"property":"edidInfo"}))?;
    for k in ["data", "deviceInfo"] {
        let list = obj[k].as_array_mut().ok_or("missing EDID rows")?;
        list.sort_by_key(|r| std::cmp::Reverse(r["inputPort"].as_u64()));
    }
    Ok(json!({"data":obj["data"],"deviceInfo":obj["deviceInfo"]}))
}
pub(super) fn menu() -> Result<[String; 5]> {
    let v = luna(
        "menu",
        json!({"category":"sound","keys":["soundOutput","soundOutputDigital","eArcSupport","inputAudioFormatHDMI1","inputAudioFormatHDMI3"]}),
    )?;
    menu_from(&v["settings"])
}
pub(super) fn menu_from(s: &Value) -> Result<[String; 5]> {
    Ok([
        field(s, "soundOutput")?,
        field(s, "soundOutputDigital")?,
        field(s, "eArcSupport")?,
        field(s, "inputAudioFormatHDMI3")?,
        field(s, "inputAudioFormatHDMI1")?,
    ])
}

#[test]
fn full_menu_retains_the_same_recovery_subset() {
    let mut v = json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on",
        "inputAudioFormatHDMI1":"bitstream","inputAudioFormatHDMI2":"pcm",
        "inputAudioFormatHDMI3":"bitstream","inputAudioFormatHDMI4":"pcm"});
    assert_eq!(menu_from(&v).unwrap(), ORDINARY);
    for key in [
        "soundOutput",
        "soundOutputDigital",
        "eArcSupport",
        "inputAudioFormatHDMI1",
        "inputAudioFormatHDMI3",
    ] {
        let old = v[key].take();
        assert!(menu_from(&v).is_err());
        v[key] = json!("other");
        assert_ne!(menu_from(&v).unwrap(), ORDINARY);
        v[key] = old;
    }
}
fn field(v: &Value, k: &str) -> Result<String> {
    v[k].as_str().map(str::to_owned).ok_or("missing setting")
}
pub(super) fn display() -> Result<[String; 2]> {
    let v = luna(
        "menu",
        json!({"category":"other","dimension":{"gameInput":"hdmi3"},"keys":["gameOptimization","uhdDeepColor"]}),
    )?;
    check(v["dimension"]["gameInput"] == "hdmi3", "display dimension")?;
    Ok([
        field(&v["settings"], "gameOptimization")?,
        field(&v["settings"], "uhdDeepColor")?,
    ])
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn socket_mapping_is_device_independent() {
        assert_eq!([1, 2, 3, 4].map(driver_index), [Ok(3), Ok(2), Ok(1), Ok(0)]);
        for p in [0, 5, usize::MAX] {
            assert!(driver_index(p).is_err());
        }
        assert!(link_pair(2, 2).is_err());
    }
    #[test]
    fn binary_spd_keeps_pin_strict() {
        assert_eq!(
            cable_level(b"spd_vendor_name:\"\xe8YAMAHA\"\nlink_hdmi_5v:1\n").unwrap(),
            1
        );
        assert_eq!(
            cable_level(b"link_hdmi_5v:0\r\nspd_product_description:\xd1").unwrap(),
            0
        );
        for bad in [
            b"spd_vendor_name:link_hdmi_5v:1".as_slice(),
            b"link_hdmi_5v:\xe81",
            b"link_hdmi_5v:0\nlink_hdmi_5v:1",
            b"link_hdmi_5v:1\nlink_hdmi_5v:1",
            b"link_hdmi_5v:1x",
        ] {
            assert!(cable_level(bad).is_err());
        }
    }
}
