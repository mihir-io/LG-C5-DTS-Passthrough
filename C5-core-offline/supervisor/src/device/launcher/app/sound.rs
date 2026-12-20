//! Explicit TV sound-menu changes only. No setting is written by the
//! checklist reader, startup, polling, installation or driver recovery.
use super::*;

type Choices = &'static [(&'static str, &'static str)];
// (LG key, (fixed operation, LG value)[]). Neither is taken from the request.
const FIELDS: &[(&str, Choices)] = &[
    (
        "soundOutput",
        &[
            ("outputHdmi", "external_arc"),
            ("outputOptical", "external_optical"),
            ("outputSpeakers", "tv_speaker"),
        ],
    ),
    (
        "soundOutputDigital",
        &[
            ("digitalPass", "passThrough"),
            ("digitalAuto", "auto"),
            ("digitalPcm", "pcm"),
        ],
    ),
    ("eArcSupport", &[("earcOn", "on"), ("earcOff", "off")]),
    (
        "inputAudioFormatHDMI1",
        &[("hdmi1Bitstream", "bitstream"), ("hdmi1Pcm", "pcm")],
    ),
    (
        "inputAudioFormatHDMI2",
        &[("hdmi2Bitstream", "bitstream"), ("hdmi2Pcm", "pcm")],
    ),
    (
        "inputAudioFormatHDMI3",
        &[("hdmi3Bitstream", "bitstream"), ("hdmi3Pcm", "pcm")],
    ),
    (
        "inputAudioFormatHDMI4",
        &[("hdmi4Bitstream", "bitstream"), ("hdmi4Pcm", "pcm")],
    ),
];

fn action(name: &str) -> Result<(&'static str, &'static str)> {
    FIELDS
        .iter()
        .find_map(|(key, values)| values.iter().find(|v| v.0 == name).map(|v| (*key, v.1)))
        .ok_or("unknown sound setting")
}

fn settings(call: &mut impl FnMut(&str, Value) -> Result<Value>) -> Result<Value> {
    let keys: Vec<_> = FIELDS.iter().map(|v| v.0).collect();
    let reply = call("menu", json!({"category":"sound","keys":keys}))?;
    let input = reply["settings"]
        .as_object()
        .ok_or("settings read failed")?;
    let mut out = json!({});
    for &(key, allowed) in FIELDS {
        let v = input.get(key).and_then(Value::as_str);
        out[key] = json!(v.filter(|s| allowed.iter().any(|item| item.1 == *s)));
    }
    Ok(out)
}

fn snapshot(mut call: impl FnMut(&str, Value) -> Result<Value>) -> Result<Value> {
    let s = settings(&mut call)?;
    // A menu preference alone does not prove a receiver is connected.
    let state = call("state", json!({})).unwrap_or_default();
    let info = call("info", json!({})).unwrap_or_default();
    let port = info["arcHDMIPort"].as_u64().filter(|p| (1..=4).contains(p));
    let link = if s["soundOutput"] == "external_arc" && state["audioDeviceType"] == "arc" {
        match state["arcActivation"].as_str() {
            Some("eARC") if s["eArcSupport"] == "on" && info["eARC"] == true => Some("eARC"),
            Some("ARC") => Some("ARC"),
            _ => None,
        }
    } else {
        None
    };
    Ok(json!({"settings":s,"returnPort":port,"link":link}))
}

fn change(
    name: &str,
    mut call: impl FnMut(&str, Value) -> Result<Value>,
    mut wait: impl FnMut(),
    foreground_check: impl FnOnce() -> Result<()>,
) -> Result<Value> {
    let (key, wanted) = action(name)?;
    let before = settings(&mut call)?;
    check(before[key].is_string(), "unavailable sound setting")?;
    if before[key] == wanted {
        return Ok(json!({"changed":false,"verified":true}));
    }
    let choices = call("choices", json!({"category":"sound","key":key}))?;
    check(
        choices["values"]["arrayExt"]
            .as_array()
            .is_some_and(|values| {
                values
                    .iter()
                    .any(|v| v["value"] == wanted && v["visible"] == true && v["active"] == true)
            }),
        "unavailable sound setting",
    )?;
    // Never toggle based on a stale menu, retry a write or copy other keys.
    check(settings(&mut call)? == before, "sound settings changed")?;
    foreground_check()?;
    call(
        "setting",
        json!({"category":"sound","settings":{(key):wanted}}),
    )?;
    let mut matched = false;
    for i in 0..6 {
        if i != 0 {
            wait();
        }
        let ok = settings(&mut call)?[key] == wanted;
        if ok && matched {
            return Ok(json!({"changed":true,"verified":true}));
        }
        matched = ok;
    }
    Err("sound setting unconfirmed")
}

pub(super) fn reconnect(guard: impl FnOnce() -> Result<()>) -> Result<()> {
    change("outputHdmi", luna, || sleep(160), guard).map(|_| ())
}

pub(super) fn command(name: &str) -> Result<Value> {
    if name != "read" {
        action(name)?;
    }
    production()?;
    support::target()?;
    system()?;
    if name == "read" {
        return snapshot(luna);
    }
    let l = Layout::system();
    let _installer = trusted_disk(&l)?;
    if l.present()? {
        let app = self_bytes()?;
        l.verify(&app)?;
        l.original(&app)?;
        let d = store_for(&l.root, &app)?;
        check(
            matches!(
                status(d)?["state"].as_str(),
                Some("disabled" | "loaded" | "waiting" | "armed")
            ),
            "unstable audio state",
        )?;
    } else {
        check(!l.residual()?, "restore previous release first")?;
        preflight()?;
    }
    change(
        name,
        luna,
        || sleep(160),
        || check(foreground()? == "manager", "open the audio app"),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> Value {
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on",
        "inputAudioFormatHDMI1":"bitstream","inputAudioFormatHDMI2":"bitstream",
        "inputAudioFormatHDMI3":"bitstream","inputAudioFormatHDMI4":"pcm"})
    }
    #[test]
    fn read_is_filtered_and_never_infers_a_link_from_a_preference() {
        let mut input = sample();
        input["extra"] = json!("private");
        input["inputAudioFormatHDMI3"] = json!("unknown");
        for (enabled, kind, hw, expected) in [
            ("on", "eARC", true, Some("eARC")),
            ("off", "eARC", true, None),
            ("on", "eARC", false, None),
            ("on", "ARC", true, Some("ARC")),
            ("on", "unknown", true, None),
        ] {
            input["eArcSupport"] = json!(enabled);
            let report = snapshot(|op, body| match op {
                "menu" => {
                    assert_eq!(body["keys"].as_array().unwrap().len(), 7);
                    Ok(json!({"settings":input}))
                }
                "state" => Ok(json!({"audioDeviceType":"arc","arcActivation":kind})),
                "info" => Ok(json!({"arcHDMIPort":2,"eARC":hw})),
                _ => panic!("unexpected write"),
            })
            .unwrap();
            assert_eq!(report["link"], json!(expected));
            assert_eq!(report["returnPort"], 2);
            assert!(report["settings"]["inputAudioFormatHDMI3"].is_null());
            assert!(report["settings"].get("extra").is_none());
            assert_eq!(report["settings"]["inputAudioFormatHDMI4"], "pcm");
        }
        let fallback = snapshot(|op, _| {
            if op == "menu" {
                Ok(json!({"settings":sample()}))
            } else {
                Err("offline")
            }
        })
        .unwrap();
        assert!(fallback["link"].is_null() && fallback["returnPort"].is_null());
    }
    #[test]
    fn every_control_writes_just_one_fixed_key_and_skips_duplicate_writes() {
        let mut names = std::collections::BTreeSet::new();
        for &(key, options) in FIELDS {
            for &(op, wanted) in options {
                assert!(names.insert(op));
                let mut input = sample();
                input[key] = json!(options.iter().find(|p| p.1 != wanted).unwrap().1);
                let mut writes = 0;
                for expected in [true, false] {
                    let reply=change(op,|method,payload|match method{
                        "menu"=>Ok(json!({"settings":input})),
                        "choices"=>{assert_eq!(payload,json!({"category":"sound","key":key}));Ok(json!({"values":{"arrayExt":[{"value":wanted,"visible":true,"active":true}]}}))},
                        "setting"=>{assert_eq!(payload,json!({"category":"sound","settings":{(key):wanted}}));input[key]=json!(wanted);writes+=1;Ok(json!({}))},
                        _=>panic!(),
                    },||{},||Ok(())).unwrap();
                    assert_eq!(reply["changed"], expected);
                    assert_eq!(reply["verified"], true);
                }
                assert_eq!(writes, 1);
            }
        }
        assert_eq!(names.len(), 16);
        for name in [
            "",
            "soundOutput",
            "set",
            "hdmi0Pcm",
            "hdmi5Bitstream",
            "volume",
            "read",
        ] {
            assert!(action(name).is_err());
        }
    }
    #[test]
    fn bad_values_busy_app_and_stale_or_failed_reads_never_trigger_a_second_write() {
        for case in [
            "unknown", "missing", "hidden", "inactive", "changed", "away", "declined", "stale",
            "flapping", "late",
        ] {
            let mut reads = 0;
            let mut writes = 0;
            let result = change(
                "digitalPass",
                |op, _| match op {
                    "menu" => {
                        reads += 1;
                        let mut v = sample();
                        v["soundOutputDigital"] = match case {
                            "unknown" => json!("other"),
                            "missing" => Value::Null,
                            "changed" if reads > 1 => json!("pcm"),
                            "flapping" if reads % 2 == 0 && writes > 0 => json!("passThrough"),
                            "late" if reads >= 5 => json!("passThrough"),
                            _ => json!("auto"),
                        };
                        Ok(json!({"settings":v}))
                    }
                    "choices" => Ok(
                        json!({"values":{"arrayExt":[{"value":"passThrough","active":case!="inactive","visible":case!="hidden"}]}}),
                    ),
                    "setting" => {
                        writes += 1;
                        if case == "declined" {
                            Err("rejected")
                        } else {
                            Ok(json!({}))
                        }
                    }
                    _ => panic!(),
                },
                || {},
                || check(case != "away", "app closed"),
            );
            assert_eq!(result.is_ok(), case == "late", "{case}");
            assert_eq!(
                writes,
                usize::from(matches!(case, "declined" | "stale" | "flapping" | "late")),
                "{case}"
            );
        }
    }
}
