//! Return only derived, typed fields. Never relay a Luna result, firmware
//! contents, symbols, paths, syslog, network data, serial numbers or EDIDs.
use super::*;
use std::path::Path;

const MODEL: &str = "OLED77C5PUA";
const FIRMWARE: &str = "33.31.69";
const RELEASE: &str = "5.4.268-329.ptl4tv.5";
// Optional comparison data, never an activation decision. Only these public
// library names and derived metadata can leave the machine in this report.
const AUDIO: [(&str, &str); 6] = [
    (
        "libarccontrollerLib.so.1.0.0",
        "a9bc298efdb0f5df679d349bbe856db06fc6cb66cf92ca1b5cb0d69fe3a6d00e",
    ),
    (
        "libextinput-service.so.1.0.0",
        "4f2da2fa6433f327b6b8737e479ca53003746ec7916de1ddc48485151a5aff11",
    ),
    (
        "libumi.so.1.0.0",
        "f1ac7b61ac389af0329f36112e3b316c1f8575b1fecf79aed07986d1a873a764",
    ),
    (
        "libhdmi-conn-protocol.so.1.0.0",
        "3ead7e6c1595f06dcf35b281953bfc6b48c3a89e7bbfe0580b8e1f3d76d62b0c",
    ),
    (
        "libdile_audio_direct.so.1",
        "436019c00b6fb788b26487945ae1ec2eb9386a56430b716794ffad04a5ffc26c",
    ),
    (
        "libaudcommon.so.1",
        "a4df15e082096e6c60c7091b81f90f4fe0a6c5ae07173867ca4a0b05bfd5087f",
    ),
];

fn identity() -> Result<Value> {
    luna(
        "identity",
        json!({"keys":["modelName","firmwareVersion","sdkVersion"]}),
    )
}
fn matches_target(d: &Value) -> bool {
    d["returnValue"] == true
        && matches!(d["modelName"].as_str(), Some(MODEL | "OLED77C5PUA.DUSQLJR"))
        && d["firmwareVersion"] == FIRMWARE
}
pub(super) fn target() -> Result<()> {
    check(
        matches_target(&identity()?),
        "unsupported television or firmware",
    )
}
fn version(v: &str) -> Option<&str> {
    let mut fields = v.split('.');
    for _ in 0..3 {
        let f = fields.next()?;
        if !(1..=4).contains(&f.len()) || !f.bytes().all(|c| c.is_ascii_digit()) {
            return None;
        }
    }
    fields.next().is_none().then_some(v)
}
fn oled_code(model: &str) -> Option<&str> {
    let name = model.split('.').next()?;
    let b = name.as_bytes();
    (b.len() == 11
        && name.starts_with("OLED")
        && b[4..6].iter().all(u8::is_ascii_digit)
        && b[6].is_ascii_uppercase()
        && b[7].is_ascii_digit()
        && b[8..].iter().all(u8::is_ascii_uppercase))
    .then_some(name)
}
fn platform(d: &Value, release: &str) -> Value {
    let field = |k: &str| d[k].as_str().unwrap_or_default();
    let base = release.split(['-', '+']).next().unwrap_or_default();
    json!({"model":oled_code(field("modelName")),"firmware":version(field("firmwareVersion")),
        "webOS":version(field("sdkVersion")), "target":matches_target(d),
        "kernelVersion":version(base),"releaseMatches":release==RELEASE,
        "releaseSha256":(!release.is_empty()).then(||sha(release.as_bytes())),
        "supervisorVersion":env!("CARGO_PKG_VERSION"),"eventStartup":cfg!(feature="event-startup")})
}
fn fingerprint(bytes: &[u8], expected: &str) -> Value {
    let digest = sha(bytes);
    let elf = bytes.starts_with(b"\x7fELF") && bytes.len() >= 20 && bytes[5] == 1;
    let class = if elf {
        match bytes[4] {
            1 => Some(32),
            2 => Some(64),
            _ => None,
        }
    } else {
        None
    };
    json!({"sha256":digest,"bytes":bytes.len(),"matches":digest==expected,
         "elfBits":class,"machine":elf.then(||u16::from_le_bytes([bytes[18],bytes[19]]))})
}
fn accessible(p: &str) -> bool {
    Path::new(p).is_file()
}
// Consume only the typed trace reader. Never pass through file contents,
// parser errors, filesystem paths or information from another log.
fn add_history(report: &mut Value, trace: Result<Value>) {
    match trace {
        Ok(t) if t["events"].as_array().is_some_and(|rows| !rows.is_empty()) => {
            report["verbose"] = json!({"status":t["status"],"events":t["events"]});
        }
        Ok(_) => {}
        Err(_) => report["verboseUnavailable"] = json!(true),
    }
}
pub(super) fn export() -> Value {
    let d = identity().unwrap_or(Value::Null);
    let release = text("/proc/sys/kernel/osrelease").unwrap_or_default();
    let release = release.trim();
    let index = driver::stock_files(release);
    let modules=driver::STOCK.map(|(name,expected)|{
        let file=index.as_ref().ok().and_then(|s|s.get(name));
        let bytes=file.and_then(|p|p.to_str()).and_then(|path|raw(path,16_777_215).ok());
        json!({"name":name,"present":file.is_some(),"fingerprint":bytes.as_deref().map(|b|fingerprint(b,expected))})
    });
    let audio = AUDIO.map(|(name, expected)| {
        let path = format!("/usr/lib/{name}");
        let present = accessible(&path);
        let bytes = if present { raw(&path, 16_777_215).ok() } else { None };
        json!({"name":name, "present":present, "fingerprint":bytes.as_deref().map(|b|fingerprint(b,expected))})
    });
    let notes = raw("/sys/kernel/notes", 131072).ok();
    let known = decode(KERNEL_ID).ok();
    let kernel_matches = notes
        .as_ref()
        .zip(known)
        .map(|(data, id)| data.windows(id.len()).any(|s| s == id));
    let sdk = platform(&d, release);
    let mut report = json!({"schema":"c5-support-v1","platform":sdk,
        "identityAvailable":!d.is_null(),"kernelBuildMatches":kernel_matches,
        "kernelNotesSha256":notes.as_deref().map(sha),
        "kernelConfigSha256":raw("/proc/config.gz",4_194_304).ok().as_deref().map(sha),
        "moduleScanComplete":index.is_ok(),"stockModules":modules,"audioLibraries":audio,
        "interfaces":{"audioModule":Path::new("/sys/module/aud").is_dir(),
            "hdmi":accessible("/proc/lgtv-driver/audio/hdmi"),"output":accessible("/proc/lgtv-driver/audio/sndout"),
            "resetCounter":accessible("/sys/module/aud/parameters/aud_dsp_reset_count"),
            "audioTimeoutMatches":number("/sys/module/aud/parameters/audio_imc_sync_timeout").ok().map(|v|v==5),
            "configurationService":model().is_ok(),"startupDirectory":Path::new(JOBS).is_dir(),
            "temporaryStorage":ram_ready(),
            "driverPresent":Path::new("/sys/module/earc_route").is_dir()},
        "supervisorSha256":raw("/proc/self/exe",4_000_000).ok().as_deref().map(sha)});
    add_history(&mut report, trace::retained());
    report
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn retained_history_is_included_even_after_logging_stops() {
        let mut report = json!({});
        add_history(&mut report, Ok(json!({"events":[],"status":"empty"})));
        assert_eq!(report, json!({}));
        for status in ["recording", "stopped", "full", "expired"] {
            let rows = json!([{"elapsed_ms":0,"event":"recording_started"},{"elapsed_ms":456,"event":"loaded"}]);
            let log =
                json!({"status":status,"active":status=="recording","bytes":82,"events":rows});
            add_history(&mut report, Ok(log));
            assert_eq!(report["verbose"], json!({"status":status,"events":rows}));
        }
        let mut unavailable = json!({});
        add_history(&mut unavailable, Err("private error"));
        assert_eq!(unavailable, json!({"verboseUnavailable":true}));
    }
    #[test]
    fn explicit_firmware_and_model_only() {
        let mut d = json!({"modelName":MODEL,"firmwareVersion":FIRMWARE,"returnValue":true});
        assert!(matches_target(&d));
        d["modelName"] = json!("OLED77C5PUA.DUSQLJR");
        assert!(matches_target(&d));
        for model in [
            "OLED77C4PUA",
            "OLED77C5PUA.demo",
            "OLED77C5PUA ",
            "",
            "OLED77C5PUA/..",
        ] {
            d["modelName"] = json!(model);
            assert!(!matches_target(&d));
        }
        d["modelName"] = json!(MODEL);
        d["firmwareVersion"] = json!("33.31.70");
        assert!(!matches_target(&d));
        assert!(!matches_target(&Value::Null));
        assert!(driver::stock_files("5.4/../../tmp").is_err());
    }
    #[test]
    fn reject_raw_names_and_never_relay_fields_or_code() {
        let secret = "FORBIDDEN_PERSONAL_DATA";
        let d = json!({"modelName":format!("{MODEL}.{secret}"),"firmwareVersion":secret,
            "serialNumber":secret,"sdkVersion":"10.3.1","mac":secret});
        let data = platform(&d, &format!("5.4.268-{secret}"));
        assert_eq!(data["model"], MODEL);
        assert_eq!(data["firmware"], Value::Null);
        assert!(!data.to_string().contains(secret));
        assert!(oled_code(secret).is_none());
        assert!(version("203.0.113.41").is_none());
        let f = fingerprint(secret.as_bytes(), "bogus");
        assert_eq!(f["matches"], false);
        assert_eq!(f["elfBits"], Value::Null);
        assert!(!f.to_string().contains(secret));
    }
}
