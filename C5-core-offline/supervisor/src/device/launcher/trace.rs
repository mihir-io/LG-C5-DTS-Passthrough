//! Opt-in release diagnostics. No paths, messages or payloads from callers.
//! Both processes use the same small, private tmpfs file. A diagnostic
//! failure never blocks the owner's release or grants a load permission.
use super::*;
use std::fs::{self, File, OpenOptions};
use std::io::{Read, Write};
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::Path;

const DIR: &str = "/tmp/c5-dts-debug";
const LIMIT: u64 = 16384;
const PERIOD: u64 = 900_000_000;
#[derive(Debug, Clone, Copy, serde::Serialize, serde::Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(in crate::device) enum Event {
    RecordingStarted,
    Enabled,
    Listening,
    ProfileRequested,
    ProfileVerified,
    ProfileUnconfirmed,
    ProfileSuppressed,
    Claimed,
    AuditComplete,
    Loaded,
    Verified,
    StandbyPower,
    StandbyAudio,
    StandbyRead,
    StandbySampling,
    StandbyClock,
    StandbyChanged,
    StandbyGap,
    StandbyReady,
    StandbyReleased,
    StandbyAck,
    BootUnconfirmed,
    OwnerFailed,
    HealthFailed,
    ReleaseFailed,
    AckFailed,
    RearmFailed,
    PowerHint,
    PowerFallback,
    Standby,
    Awake,
    Retired,
    ModelRestored,
    DisableRequested,
    Stopped,
    Refused,
}

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Row {
    elapsed_ms: u64,
    event: Event,
}

enum Action {
    Start,
    Stop,
    Clear,
    Read,
    Add(Event),
}

fn access(dir: &Path, uid: u32, time: u64, action: Action) -> Result<Value> {
    let start = matches!(action, Action::Start);
    let empty = || json!({"active":false, "status":"empty","events":[]});
    if !disk(dir.try_exists())? {
        if !start {
            return Ok(empty());
        }
        disk(fs::DirBuilder::new().mode(0o700).create(dir))?;
    }
    let meta = disk(dir.symlink_metadata())?;
    check(
        meta.is_dir()
            && meta.uid() == uid
            && meta.mode() & 0o7777 == 0o700
            && disk(dir.canonicalize())? == dir,
        "debug directory",
    )?;
    let lock = disk(File::open(dir))?;
    check(lock.try_lock().is_ok(), "debug busy")?;
    let _exclusive = Exclusive(lock);
    let path = dir.join("trace");
    if let Ok(m) = path.symlink_metadata() {
        check(
            m.is_file()
                && m.nlink() == 1
                && m.uid() == uid
                && m.mode() & 0o7777 == 0o600
                && m.dev() == meta.dev()
                && m.len() <= LIMIT,
            "debug file",
        )?;
        if start || matches!(action, Action::Clear) {
            disk(fs::remove_file(&path))?;
        }
    }
    if matches!(action, Action::Clear) {
        disk(fs::remove_dir(dir))?;
        return Ok(empty());
    }
    if start {
        let mut f = disk(
            OpenOptions::new()
                .create_new(true)
                .write(true)
                .mode(0o600)
                .open(&path),
        )?;
        // A fixed-width flag lets us stop even when no space is left.
        disk(writeln!(f, "+{time}"))?;
        return Ok(
            json!({"active":true,"status":"recording","seconds":PERIOD/1_000_000,"maxBytes":LIMIT}),
        );
    }
    let mut data = String::new();
    let mut input = disk(File::open(&path))?.take(LIMIT + 1);
    disk(input.read_to_string(&mut data))?;
    check(data.len() <= LIMIT as usize, "debug size")?;
    let mut lines = data.lines();
    let header = lines.next().ok_or("debug time")?;
    let flag = header.as_bytes().first().copied().ok_or("debug time")?;
    let mark = |byte: u8| -> Result<()> {
        let mut f = disk(OpenOptions::new().write(true).open(&path))?;
        disk(f.write_all(&[byte]))
    };
    // A stopped session never needs a start time again. Older files used
    // a plain numeric header. The first byte can still mark them stopped.
    let elapsed = match flag {
        b'S' | b'F' if header[1..].bytes().all(|v| v.is_ascii_digit()) => 0,
        b'+' | b'0'..=b'9' => {
            let stamp = header.parse::<u64>().map_err(|_| "debug time")?;
            time.checked_sub(stamp).ok_or("debug clock")?
        }
        _ => return Err("debug time"),
    };
    // "awake" is the shortest event name. The timestamp grows over time.
    let minimal =
        r#"{"elapsed_ms":,"event":"awake"}"#.len() + 1 + (elapsed / 1000).to_string().len();
    let mut status = match flag {
        b'S' => "stopped",
        b'F' => "full",
        _ if data.len() + minimal > LIMIT as usize => "full",
        _ if elapsed >= PERIOD => "expired",
        _ => "recording",
    };
    if matches!(action, Action::Stop) && status == "recording" {
        mark(b'S')?;
        status = "stopped";
    }
    let active = status == "recording";
    if let Action::Add(event) = action {
        if active {
            let row = Row {
                elapsed_ms: elapsed / 1000,
                event,
            };
            let line = serde_json::to_string(&row).map_err(|_| "debug row")? + "\n";
            if data.len() + line.len() <= LIMIT as usize {
                let mut f = disk(OpenOptions::new().append(true).open(&path))?;
                disk(f.write_all(line.as_bytes()))?;
            } else {
                // Once a complete event no longer fits, do not skip it and
                // append smaller, later events out of context.
                mark(b'F')?;
            }
        }
        return Ok(Value::Null);
    }
    let events = lines
        .map(|s| serde_json::from_str::<Row>(s).map_err(|_| "invalid debug record"))
        .collect::<Result<Vec<_>>>()?;
    check(
        events.iter().all(|e| e.elapsed_ms < PERIOD / 1000),
        "invalid elapsed time",
    )?;
    Ok(
        json!({"active":active,"status":status,"events":events,"limitBytes":LIMIT,"bytes":data.len()}),
    )
}
fn run(action: Action) -> Result<Value> {
    check(
        rustix::process::geteuid().is_root()
            && disk(rustix::fs::fstatfs(disk(File::open("/tmp"))?).map_err(Into::into))?.f_type
                == 0x01021994,
        "debug requires private RAM storage",
    )?;
    access(Path::new(DIR), 0, now(), action)
}
pub(in crate::device) fn record(event: Event) {
    super::syslog::log(event);
    if !cfg!(test) && Path::new(DIR).exists() {
        let _ = run(Action::Add(event));
    }
}
pub(super) fn retained() -> Result<Value> {
    if disk(Path::new(DIR).try_exists())? {
        run(Action::Read)
    } else {
        Ok(Value::Null)
    }
}
pub(super) fn command(verb: &str) -> Result<Value> {
    run(match verb {
        "on" => {
            let result = run(Action::Start)?;
            record(Event::RecordingStarted);
            return Ok(result);
        }
        "off" => Action::Stop,
        "clear" => Action::Clear,
        "show" => Action::Read,
        _ => return Err("invalid diagnostics option"),
    })
}
#[cfg(test)]
mod tests {
    use super::super::tests::Scratch;
    use super::*;
    #[test]
    fn quiet_by_default_bounded_and_expiring() {
        let s = Scratch::new();
        let p = s.0.join("debug");
        let op = |when, a| access(&p, rustix::process::geteuid().as_raw(), when, a);
        op(0, Action::Add(Event::Claimed)).unwrap();
        assert!(!p.exists());
        op(10, Action::Start).unwrap();
        op(11, Action::Add(Event::Loaded)).unwrap();
        op(PERIOD + 10, Action::Add(Event::Verified)).unwrap();
        let q = op(PERIOD + 20, Action::Read).unwrap();
        assert_eq!(q["active"], false);
        assert_eq!(q["events"], json!([{"elapsed_ms":0,"event":"loaded"}]));
        op(1, Action::Start).unwrap();
        for i in 1..510 {
            op(i, Action::Add(Event::DisableRequested)).unwrap();
        }
        let used = p.join("trace").metadata().unwrap().len();
        assert!((LIMIT - 80..=LIMIT).contains(&used));
        let full = op(511, Action::Read).unwrap();
        assert_eq!(full["active"], false);
        assert_eq!(full["status"], "full");
        op(511, Action::Add(Event::Awake)).unwrap();
        assert_eq!(full, op(511, Action::Read).unwrap());
        op(512, Action::Clear).unwrap();
        assert!(!p.exists());
    }
    #[test]
    fn stop_retains_history_until_explicit_clear_or_new_session() {
        let s = Scratch::new();
        let p = s.0.join("debug");
        let op = |time, action| access(&p, rustix::process::geteuid().as_raw(), time, action);
        op(0, Action::Start).unwrap();
        op(12000, Action::Add(Event::Awake)).unwrap();
        let held = op(14000, Action::Stop).unwrap();
        assert_eq!(held["events"], json!([{"event":"awake","elapsed_ms":12}]));
        assert_eq!(held["status"], "stopped");
        assert_eq!(held["active"], false);
        op(16000, Action::Add(Event::Verified)).unwrap();
        assert_eq!(held, op(PERIOD * 2, Action::Read).unwrap());
        op(5, Action::Start).unwrap();
        assert_eq!(op(6, Action::Read).unwrap()["events"], json!([]));
        op(5000, Action::Add(Event::Retired)).unwrap();
        let prior = op(PERIOD + 5, Action::Read).unwrap();
        assert_eq!(prior["status"], "expired");
        assert_eq!(prior["events"].as_array().unwrap().len(), 1);
        assert_eq!(op(PERIOD + 9, Action::Stop).unwrap(), prior);
        assert_eq!(op(PERIOD + 10, Action::Clear).unwrap()["events"], json!([]));
        assert!(!p.exists());
    }
    #[test]
    fn never_export_untyped_lines_or_touch_redirected_files() {
        let s = Scratch::new();
        let p = s.0.join("debug");
        let op = |a| access(&p, rustix::process::geteuid().as_raw(), 1, a);
        op(Action::Start).unwrap();
        let f = p.join("trace");
        fs::write(
            &f,
            "1\n{\"event\":\"loaded\",\"elapsed_ms\":0,\"raw\":\"identifier\"}\n",
        )
        .unwrap();
        assert!(op(Action::Read).is_err());
        fs::remove_file(&f).unwrap();
        let victim = s.0.join("victim");
        fs::write(&victim, "test").unwrap();
        std::os::unix::fs::symlink(&victim, &f).unwrap();
        for a in [
            Action::Add(Event::Loaded),
            Action::Start,
            Action::Stop,
            Action::Clear,
            Action::Read,
        ] {
            assert!(op(a).is_err());
        }
        assert_eq!(fs::read_to_string(victim).unwrap(), "test");
    }
}
