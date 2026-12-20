//! Only the manual Manage action may foreground an HDMI input. Automatic
//! refresh uses the TV's hidden preload path while the manager stays in front.
mod background;
use super::*;
pub(in crate::device::launcher::app) use background::prepare_inputs;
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

// A successful launch can resume a cached process which never reads
// the overlay. Watch only the private RAM directory, not the whole TV.
// The writer replaces next.xml atomically. Neither its own writes nor
// a read of the QML template are evidence that the reader is running.
struct ReaderWatch(rustix::fd::OwnedFd, i32);

impl ReaderWatch {
    fn start(dir: &Path) -> Result<Self> {
        use rustix::fs::inotify::*;
        let fd = init(CreateFlags::CLOEXEC | CreateFlags::NONBLOCK)
            .map_err(|_| "panel observation unavailable")?;
        let wd =
            add_watch(&fd, dir, WatchFlags::ACCESS).map_err(|_| "panel observation unavailable")?;
        Ok(Self(fd, wd))
    }

    fn observed(&self) -> Result<bool> {
        use rustix::fs::inotify::*;
        let mut buf = [std::mem::MaybeUninit::uninit(); 1024];
        let mut reader = Reader::new(&self.0, &mut buf);
        for _ in 0..32 {
            match reader.next() {
                Ok(event)
                    if event.wd() == self.1
                        && event.events().contains(ReadFlags::ACCESS)
                        && event
                            .file_name()
                            .is_some_and(|s| s.to_bytes() == b"live.xml") =>
                {
                    return Ok(true)
                }
                Ok(_) => (),
                Err(rustix::io::Errno::WOULDBLOCK) => return Ok(false),
                Err(_) => return Err("panel observation unavailable"),
            }
        }
        Err("panel observation unavailable")
    }
}

fn launch_and_confirm(id: &str) -> Result<()> {
    check(foreground()? == "manager", "open the audio app")?;
    let port = id
        .strip_prefix("com.webos.app.hdmi")
        .ok_or("unknown input")?;
    let watch = ReaderWatch::start(Path::new(DIR))?;
    luna("input", json!({"id":id}))?;
    let end = now() + 4_500_000;
    let mut read = false;
    loop {
        read |= watch.observed()?;
        if read && foreground().is_ok_and(|s| s == port) {
            return ours();
        }
        check(now() < end, "HDMI reader not confirmed")?;
        sleep(150);
    }
}

fn with_fresh_panel<T>(launch: impl FnOnce() -> Result<T>) -> Result<T> {
    if Path::new(MARKER)
        .symlink_metadata()
        .is_err_and(|e| e.kind() == std::io::ErrorKind::NotFound)
    {
        check(
            !disk(Path::new(SAVED).try_exists())?,
            "preload pause in progress",
        )?;
        return launch();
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
        launch()
    })();
    drop(child.stdin.take());
    check(
        disk(child.wait())?.success() && Path::new(MARKER).is_file() && !Path::new(SAVED).exists(),
        "preload restore not confirmed",
    )?;
    launch
}

fn viewer(id: &str) -> Result<Option<Value>> {
    let list = luna("running", json!({}))?;
    let apps = list["running"].as_array().ok_or("no app list")?;
    check(
        apps.iter().all(|item| item["id"].is_string()),
        "invalid app list",
    )?;
    let mut matches = apps.iter().filter(|item| item["id"] == id);
    let entry = matches.next().cloned();
    check(matches.next().is_none(), "ambiguous HDMI app")?;
    Ok(entry)
}

fn session(d: &Store) -> Result<&'static str> {
    Ok(lifecycle(
        disk(d.status())?.map(|s| s.0),
        disk(d.request())?,
        disk(d.busy())?,
        owner()? != 0,
    ))
}

fn eligible(d: &Store) -> Result<()> {
    check(
        matches!(session(d)?, "waiting" | "loaded"),
        "DTS is not ready",
    )?;
    valid_dir()?;
    check(foreground()? == "manager", "open the audio app")
}

// Enable can return before the listener has attached the verified panel.
// Never rely on a fixed delay or close an input during a pending shutdown.
fn wait_for_panel(d: &Store) -> Result<()> {
    let deadline = now() + 8_000_000;
    loop {
        check(foreground()? == "manager", "open the audio app")?;
        match session(d)? {
            "waiting" | "loaded" if valid_dir().is_ok() => return Ok(()),
            "armed" | "waiting" | "starting_or_releasing" | "loaded" if now() < deadline => {
                sleep(240)
            }
            "waiting" | "loaded" => return Err("panel not attached"),
            _ => return Err("DTS is not ready"),
        }
    }
}

fn close_cached(id: &str, d: &Store) -> Result<bool> {
    if viewer(id)?.is_some() {
        eligible(d)?;
        luna("close-input", json!({"id":id}))?;
        for _ in 0..8 {
            sleep(150);
            if viewer(id)?.is_none() {
                return Ok(true);
            }
        }
        return Ok(false);
    }
    Ok(true)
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
    let d = store_for(&l.root, &app)?;
    let id = input_id(port, &luna("info", json!({}))?["arcHDMIPort"])?;
    wait_for_panel(&d)?;
    eligible(&d)?;
    check(
        input_id(port, &luna("info", json!({}))?["arcHDMIPort"])? == id,
        "check HDMI return port",
    )?;
    check(close_cached(&id, &d)?, "HDMI app still open")?;
    eligible(&d)?;
    check(
        input_id(port, &luna("info", json!({}))?["arcHDMIPort"])? == id,
        "check HDMI return port",
    )?;
    with_fresh_panel(|| launch_and_confirm(&id))?;
    Ok(json!({"requested":true,"readerObserved":true}))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn panel_acknowledgement_requires_a_real_read_after_the_watch_starts() {
        let dir = std::env::temp_dir().join(format!("reader-{}-{}", std::process::id(), now()));
        fs::create_dir(&dir).unwrap();
        let mut writer = Writer::default();
        writer.publish(&dir, None, 0).unwrap();
        let live = dir.join("live.xml");
        fs::read(&live).unwrap();
        let watch = ReaderWatch::start(&dir).unwrap();
        let view = dir.join("Detail.qml");
        fs::write(&view, b"template").unwrap();
        fs::read(&view).unwrap();
        writer
            .publish(
                &dir,
                Some(evidence::Reading {
                    socket: 1,
                    mode: "DTS_HD",
                }),
                42,
            )
            .unwrap();
        assert!(!watch.observed().unwrap());
        fs::read(&live).unwrap();
        assert!(watch.observed().unwrap());
        assert!(!watch.observed().unwrap());
        writer.publish(&dir, None, 44).unwrap();
        assert!(!watch.observed().unwrap());
        fs::read(&live).unwrap();
        assert!(watch.observed().unwrap());
        fs::remove_file(view).unwrap();
        fs::remove_file(live).unwrap();
        fs::remove_dir(dir).unwrap();
    }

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
