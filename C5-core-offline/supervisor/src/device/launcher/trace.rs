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
pub(super) enum Event {
    Enabled,
    Listening,
    Claimed,
    AuditComplete,
    Loaded,
    Verified,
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
    Clear,
    Read,
    Add(Event),
}

fn access(dir: &Path, uid: u32, time: u64, action: Action) -> Result<Value> {
    let start = matches!(action, Action::Start);
    let empty = || json!({"active":false, "events":[]});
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
        disk(writeln!(f, "{time}"))?;
        return Ok(json!({"active":true,"seconds":PERIOD/1_000_000,"maxBytes":LIMIT}));
    }
    let mut data = String::new();
    let mut input = disk(File::open(&path))?.take(LIMIT + 1);
    disk(input.read_to_string(&mut data))?;
    check(data.len() <= LIMIT as usize, "debug size")?;
    let mut lines = data.lines();
    let stamp = lines
        .next()
        .and_then(|t| t.parse::<u64>().ok())
        .ok_or("debug time")?;
    let elapsed = time.checked_sub(stamp).ok_or("debug clock")?;
    let active = elapsed < PERIOD && data.len() < LIMIT as usize;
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
            }
        }
        return Ok(Value::Null);
    }
    let events = lines
        .map(|s| serde_json::from_str::<Row>(s).map_err(|_| "invalid debug record"))
        .collect::<Result<Vec<_>>>()?;
    Ok(json!({"active":active,"events":events,"limitBytes":LIMIT,"bytes":data.len()}))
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
pub(super) fn record(event: Event) {
    if !cfg!(test) && Path::new(DIR).exists() {
        let _ = run(Action::Add(event));
    }
}
pub(super) fn command(verb: &str) -> Result<Value> {
    run(match verb {
        "on" => Action::Start,
        "off" => Action::Clear,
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
        op(512, Action::Clear).unwrap();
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
            Action::Clear,
            Action::Read,
        ] {
            assert!(op(a).is_err());
        }
        assert_eq!(fs::read_to_string(victim).unwrap(), "test");
    }
}
