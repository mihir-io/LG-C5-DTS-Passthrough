//! LG's background input preload, as used by preload-last-input.sh on
//! the supported firmware. Never retry with an ordinary (visible) launch.
use super::*;
use rustix::fs::inotify;

const INPUTS: [&str; 4] = [
    "com.webos.app.hdmi1",
    "com.webos.app.hdmi2",
    "com.webos.app.hdmi3",
    "com.webos.app.hdmi4",
];

fn request(id: &str) -> Result<Value> {
    check(INPUTS.contains(&id), "unknown input")?;
    Ok(json!({"id":id,"preload":"partial","launchHidden":true,"noSplash":true,"params":{}}))
}

// A hidden input has no active stream. It opens the mounted QML, but
// live.xml is deliberately first read on activation. Watch that exact
// inode ONLY after our own integrity checks and the guard's checks.
struct ViewWatch(rustix::fd::OwnedFd, i32);
impl ViewWatch {
    fn start(path: &Path) -> Result<Self> {
        use inotify::*;
        let fd = init(CreateFlags::CLOEXEC | CreateFlags::NONBLOCK)
            .map_err(|_| "panel observation unavailable")?;
        let wd =
            add_watch(&fd, path, WatchFlags::OPEN).map_err(|_| "panel observation unavailable")?;
        Ok(Self(fd, wd))
    }
    fn opened(&self) -> Result<bool> {
        use inotify::*;
        let mut buf = [std::mem::MaybeUninit::uninit(); 512];
        let mut reader = Reader::new(&self.0, &mut buf);
        match reader.next() {
            Ok(e) if e.wd() == self.1 && e.events().contains(ReadFlags::OPEN) => Ok(true),
            Err(rustix::io::Errno::WOULDBLOCK) => Ok(false),
            _ => Err("panel observation unavailable"),
        }
    }
}

// A restored inputcommon snapshot can have the right app-manager ID
// and still be running the old panel. Require a new hidden launch for
// this exact input as well as observing the overlay open.
fn matches_launch(id: &str, cmd: &[u8]) -> bool {
    let mut argv = cmd.split(|c| *c == 0);
    if argv.next() != Some(b"/usr/bin/com.webos.app.inputcommon".as_slice()) {
        return false;
    }
    argv.next()
        .and_then(|b| serde_json::from_slice::<Value>(b).ok())
        .is_some_and(|v| v["appId"] == id && v["event"] == "launch" && v["preload"] == "partial")
}
fn hidden_pid(id: &str) -> Result<Option<u32>> {
    let Some(entry) = viewer(id)? else {
        return Ok(None);
    };
    let pid = entry["processid"]
        .as_str()
        .and_then(|s| s.parse::<u32>().ok())
        .filter(|&p| p > 1)
        .ok_or("invalid HDMI app")?;
    Ok(raw(&format!("/proc/{pid}/cmdline"), 16384)
        .is_ok_and(|cmd| matches_launch(id, &cmd))
        .then_some(pid))
}

fn preload(id: &str, d: &Store) -> Result<Option<u32>> {
    if !close_cached(id, d)? {
        return Ok(None);
    }
    eligible(d)?;
    let params = request(id)?;
    let pid = with_fresh_panel(|| {
        // This is a hidden *new* process only. A relaunch of a running
        // app can activate it. Refuse if the cache raced the close.
        if viewer(id)?.is_some() {
            return Ok(None);
        }
        check(foreground()? == "manager", "open the audio app")?;
        let watch = ViewWatch::start(Path::new(VIEW))?;
        luna("input", params)?;
        let end = now() + 3_000_000;
        while now() < end {
            if watch.opened()? {
                return hidden_pid(id);
            }
            sleep(65);
        }
        Ok(None)
    })?;
    eligible(d)?;
    Ok(pid)
}

fn prepare(
    mut load: impl FnMut(&str) -> Result<Option<u32>>,
    mut current: impl FnMut(&str) -> Result<Option<u32>>,
) -> Result<Value> {
    let mut observed = [None; 4];
    // Only one viewer at a time. The return port's viewer is also an
    // HDMI app. No route, profile or physical input is selected here.
    for (index, id) in INPUTS.iter().enumerate() {
        observed[index] = load(id)?;
    }
    let mut prepared = Vec::new();
    for (index, id) in INPUTS.iter().enumerate() {
        if let Some(pid) = observed[index] {
            if current(id)? == Some(pid) {
                prepared.push(index + 1);
            }
        }
    }
    Ok(json!({"prepared":prepared,"complete":prepared.len()==INPUTS.len()}))
}

pub(in crate::device::launcher::app) fn prepare_inputs() -> Result<Value> {
    let l = Layout::system();
    let _installer = trusted_disk(&l)?;
    let app = self_bytes()?;
    l.verify(&app)?;
    support::target()?;
    let d = store_for(&l.root, &app)?;
    wait_for_panel(&d)?;
    let end = now() + 22_000_000;
    let result = prepare(
        |id| {
            check(now() < end, "panel refresh timeout")?;
            preload(id, &d)
        },
        hidden_pid,
    )?;
    eligible(&d)?;
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn hidden_only_for_four_exact_viewers() {
        let mut ids = Vec::new();
        let report=prepare(|id|{
            let req=request(id)?;
            assert_eq!(req,json!({"id":id,"preload":"partial","noSplash":true,"launchHidden":true,"params":{}}));
            ids.push(id.to_string());
            Ok(Some(42))
        },|_|Ok(Some(42))).unwrap();
        assert_eq!(
            ids,
            (1..=4)
                .map(|p| format!("com.webos.app.hdmi{p}"))
                .collect::<Vec<_>>()
        );
        assert_eq!(report, json!({"complete":true,"prepared":[1,2,3,4]}));
        for bad in [
            "",
            "com.webos.app.livetv",
            "com.webos.app.hdmi5",
            "com.webos.app.hdmi1.cmd",
        ] {
            assert!(request(bad).is_err());
        }
    }

    #[test]
    fn partial_or_evicted_panels_do_not_claim_success() {
        let result = prepare(
            |id| Ok((id != INPUTS[1]).then_some(25)),
            |id| Ok(Some(if id == INPUTS[2] { 26 } else { 25 })),
        )
        .unwrap();
        assert_eq!(result, json!({"prepared":[1,4],"complete":false}));
    }

    #[test]
    fn manager_exit_aborts_batch() {
        let mut calls = 0;
        let result = prepare(
            |_| {
                calls += 1;
                if calls == 2 {
                    return Err("open the audio app");
                }
                Ok(Some(78))
            },
            |_| panic!("cancelled"),
        );
        assert!(result.is_err());
        assert_eq!(calls, 2);
    }

    #[test]
    fn old_snapshots_and_visible_launches_do_not_count() {
        let cmd = |id: &str, mode: &str| {
            format!(
                "/usr/bin/com.webos.app.inputcommon\0{}\0",
                json!({"appId":id,"event":"launch","preload":mode})
            )
        };
        let ok = cmd(INPUTS[3], "partial");
        assert!(matches_launch(INPUTS[3], ok.as_bytes()));
        assert!(!matches_launch(INPUTS[2], ok.as_bytes()));
        assert!(!matches_launch(INPUTS[3], cmd(INPUTS[3], "").as_bytes()));
        assert!(!matches_launch(
            INPUTS[3],
            cmd("com.webos.app.inputcommon", "partial").as_bytes()
        ));
        assert!(!matches_launch(INPUTS[3], b""));
    }

    #[test]
    fn watch_only_counts_new_opens_of_the_bound_view() {
        let dir = std::env::temp_dir().join(format!("view-{}-{}", std::process::id(), now()));
        fs::create_dir(&dir).unwrap();
        let view = dir.join("view");
        fs::write(&view, b"panel").unwrap();
        fs::read(&view).unwrap();
        let watch = ViewWatch::start(&view).unwrap();
        fs::read_dir(&dir).unwrap();
        assert!(!watch.opened().unwrap());
        drop(File::open(&view).unwrap());
        assert!(watch.opened().unwrap());
        assert!(!watch.opened().unwrap());
        fs::remove_file(view).unwrap();
        fs::remove_dir(dir).unwrap();
    }
}
