//! A cached HDMI process may never read the mounted QML. Only a confirmed
//! action from Manage can reopen a background input. Never close the active
//! input, restart the HDMI service, or leave preloading disabled on purpose.
use super::*;
use rustix::fs::{renameat_with, RenameFlags, CWD};

const MARKER: &str = "/tmp/criu_enable";
const SAVED: &str = "/tmp/c5-dts-panel/preload";

fn move_once(from: &Path, to: &Path) -> Result<()> {
    renameat_with(CWD, from, CWD, to, RenameFlags::NOREPLACE).map_err(|_| "preload flag changed")
}
struct Pause<'a> {
    source: &'a Path,
    saved: &'a Path,
    before: (u64, u64),
}
impl<'a> Pause<'a> {
    fn begin(source: &'a Path, saved: &'a Path, uid: u32) -> Result<Self> {
        let m = disk(source.symlink_metadata())?;
        check(
            m.is_file()
                && m.uid() == uid
                && m.nlink() == 1
                && m.len() == 0
                && disk(source.canonicalize())? == source
                && m.dev() == disk(saved.parent().ok_or("no directory")?.metadata())?.dev(),
            "unexpected preload flag",
        )?;
        let lease = Self {
            source,
            saved,
            before: (m.dev(), m.ino()),
        };
        move_once(source, saved)?;
        check(lease.matches(saved), "wrong preload marker")?;
        Ok(lease)
    }
    fn matches(&self, p: &Path) -> bool {
        p.symlink_metadata()
            .is_ok_and(|m| m.is_file() && (m.dev(), m.ino()) == self.before && m.len() == 0)
    }
    fn restore(&self) -> Result<()> {
        if self.matches(self.source) {
            return Ok(());
        }
        check(self.matches(self.saved), "lost preload flag")?;
        move_once(self.saved, self.source)?;
        check(self.matches(self.source), "flag verification failed")
    }
}
impl Drop for Pause<'_> {
    fn drop(&mut self) {
        let _ = self.restore();
    }
}

fn valid_dir() -> Result<()> {
    let d = Path::new(DIR);
    let m = disk(d.symlink_metadata())?;
    check(
        m.is_dir()
            && m.uid() == 0
            && m.mode() & 0o7777 == 0o711
            && disk(d.canonicalize())? == d
            && m.dev() == disk(Path::new("/tmp").metadata())?.dev(),
        "unexpected panel directory",
    )?;
    ours()
}

// Own the short pause in a separate process. Losing the caller's pipe
// restores the marker. An unresponsive launch also has a hard deadline.
pub(in crate::device::launcher::app) fn preload_guard() -> Result<()> {
    production()?;
    valid_dir()?;
    check(foreground()? == "manager", "open the audio app")?;
    let signals = receive(std::io::stdin())?;
    let pause = Pause::begin(Path::new(MARKER), Path::new(SAVED), 0)?;
    say("paused")?;
    let _ = signals.recv_timeout(Duration::from_secs(4));
    pause.restore()
}

fn fresh_launch(id: &str) -> Result<()> {
    if Path::new(MARKER)
        .symlink_metadata()
        .is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound)
    {
        check(
            !disk(Path::new(SAVED).try_exists())?,
            "preload pause in progress",
        )?;
        luna("input", json!({"id":id}))?;
        return Ok(());
    }
    let mut child = Command::new(disk(std::env::current_exe())?)
        .args(["--c5-app", "guard-preload"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .env_clear()
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .env("LANG", "C")
        .spawn()
        .map_err(|_| "preload guard unavailable")?;
    let launch = (|| {
        let events = receive(child.stdout.take().ok_or("guard unavailable")?)?;
        check(
            events.recv_timeout(Duration::from_secs(6)).as_deref() == Ok("paused"),
            "preload not paused",
        )?;
        let reply = luna("input", json!({"id":id}));
        if reply.is_ok() {
            for _ in 0..8 {
                sleep(200);
                if foreground().is_ok_and(|s| id.ends_with(&s) && s.len() == 1) {
                    break;
                }
            }
        }
        reply.map(drop)
    })();
    drop(child.stdin.take());
    check(
        disk(child.wait())?.success() && Path::new(MARKER).is_file() && !Path::new(SAVED).exists(),
        "preload restore not confirmed",
    )?;
    launch
}

fn running(id: &str) -> Result<bool> {
    let list = luna("running", json!({}))?;
    let apps = list["running"].as_array().ok_or("no app list")?;
    check(
        apps.iter().all(|item| item["id"].is_string()),
        "invalid app list",
    )?;
    Ok(apps.iter().any(|item| item["id"] == id))
}
fn input_id(port: &str, back: &Value) -> Result<String> {
    let n = match port {
        "1" => 1,
        "2" => 2,
        "3" => 3,
        "4" => 4,
        _ => return Err("unknown input"),
    };
    check(
        back.as_u64()
            .is_some_and(|p| (1..=4).contains(&p) && p != n),
        "check HDMI return port",
    )?;
    Ok(format!("com.webos.app.hdmi{n}"))
}
pub(in crate::device::launcher::app) fn open_input(port: &str) -> Result<Value> {
    let l = Layout::system();
    let _installer = trusted_disk(&l)?;
    let app = self_bytes()?;
    l.verify(&app)?;
    support::target()?;
    let eligible = || -> Result<()> {
        check(
            matches!(
                status(store_for(&l.root, &app)?)?["state"].as_str(),
                Some("waiting" | "loaded")
            ),
            "DTS is not ready",
        )?;
        valid_dir()?;
        check(foreground()? == "manager", "open the audio app")
    };
    let id = input_id(port, &luna("info", json!({}))?["arcHDMIPort"])?;
    eligible()?;
    if running(&id)? {
        check(foreground()? == "manager", "open the audio app")?;
        luna("close-input", json!({"id":id}))?;
        for _ in 0..8 {
            sleep(220);
            if !running(&id)? {
                break;
            }
        }
        check(!running(&id)?, "HDMI app still open")?;
    }
    eligible()?;
    fresh_launch(&id)?;
    Ok(json!({"requested":true}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn exclude_unknown_or_return_ports() {
        for p in 1..=4 {
            for r in 1..=4 {
                assert_eq!(input_id(&p.to_string(), &json!(r)).is_ok(), p != r);
            }
        }
        for s in ["", "0", "5", "2/", "01", "com.webos.app.home"] {
            assert!(input_id(s, &json!(2)).is_err());
        }
        assert!(input_id("1", &Value::Null).is_err());
    }
    #[test]
    fn restore_identical_marker_and_never_overwrite() {
        let tmp = std::env::temp_dir().canonicalize().unwrap().join(format!(
            "c5-flag-{}-{}",
            std::process::id(),
            now()
        ));
        fs::create_dir(&tmp).unwrap();
        let marker = tmp.join("flag");
        let saved = tmp.join("saved");
        let uid = rustix::process::geteuid().as_raw();
        fs::write(&marker, []).unwrap();
        let ino = marker.metadata().unwrap().ino();
        drop(Pause::begin(&marker, &saved, uid).unwrap());
        assert_eq!(marker.metadata().unwrap().ino(), ino);
        let pause = Pause::begin(&marker, &saved, uid).unwrap();
        fs::write(&marker, "other").unwrap();
        assert!(pause.restore().is_err());
        assert_eq!(fs::read(&marker).unwrap(), b"other");
        fs::remove_file(&marker).unwrap();
        drop(pause);
        assert_eq!(marker.metadata().unwrap().ino(), ino);
        fs::write(&marker, "nonempty").unwrap();
        assert!(Pause::begin(&marker, &saved, uid).is_err());
        fs::remove_file(marker).unwrap();
        fs::remove_dir(tmp).unwrap();
    }
}
