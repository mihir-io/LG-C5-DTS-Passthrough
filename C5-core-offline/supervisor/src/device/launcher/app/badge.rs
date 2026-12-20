//! Display-only overlay. The sole mount target is the exact stock HDMI
//! panel. Never unmount unrelated work, write to LG files or block on a
//! hardware observation while the owner is retiring the audio driver.
use super::*;
use rustix::mount::{mount_bind, unmount, UnmountFlags};
use std::fs::{self, OpenOptions, Permissions};
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{SystemTime, UNIX_EPOCH};

mod evidence;
mod panel;
mod refresh;
pub(super) use refresh::{open_input, preload_guard, prepare_inputs};

const TARGET:&str="/usr/palm/applications/com.webos.app.inputcommon/qml/Interfaces/InputBannerInterfaces/InputDetailBannerController.qml";
const DIR: &str = "/tmp/c5-dts-panel";
const VIEW: &str = "/tmp/c5-dts-panel/Detail.qml";

fn identity(p: &Path) -> Result<(u64, u64)> {
    let m = disk(p.symlink_metadata())?;
    check(
        m.is_file()
            && m.uid() == 0
            && m.mode() & 0o022 == 0
            && m.nlink() == 1
            && disk(p.canonicalize())? == p,
        "untrusted panel",
    )?;
    Ok((m.dev(), m.ino()))
}
fn mounted() -> Result<bool> {
    let data = raw("/proc/self/mountinfo", 1_048_576)?;
    let count = std::str::from_utf8(&data)
        .map_err(|_| "mount table")?
        .lines()
        .filter(|line| line.split_ascii_whitespace().nth(4) == Some(TARGET))
        .count();
    check(count <= 1, "stacked panel mounts")?;
    Ok(count == 1)
}
fn ours() -> Result<()> {
    check(
        mounted()?
            && identity(Path::new(TARGET))? == identity(Path::new(VIEW))?
            && sha(&raw(TARGET, 131072)?) == panel::EXPECTED,
        "panel not attached",
    )
}

fn write_new(path: &Path, contents: &[u8]) -> Result<()> {
    let mut f = disk(
        OpenOptions::new()
            .create_new(true)
            .write(true)
            .mode(0o400)
            .open(path),
    )?;
    disk(f.write_all(contents))?;
    disk(f.set_permissions(Permissions::from_mode(0o444)))
}

struct Mount(File);
impl Mount {
    fn lock(create: bool) -> Result<Self> {
        let dir = Path::new(DIR);
        check(
            ram_ready() && rustix::process::geteuid().is_root(),
            "badge RAM unavailable",
        )?;
        if create && !disk(dir.try_exists())? {
            disk(fs::DirBuilder::new().mode(0o711).create(dir))?;
            disk(fs::set_permissions(dir, Permissions::from_mode(0o711)))?;
        }
        let m = disk(dir.symlink_metadata())?;
        check(
            m.is_dir()
                && m.uid() == 0
                && m.mode() & 0o7777 == 0o711
                && m.dev() == disk(Path::new("/tmp").metadata())?.dev()
                && disk(dir.canonicalize())? == dir,
            "untrusted panel directory",
        )?;
        let f = disk(File::open(dir))?;
        check(
            f.try_lock().is_ok() && disk(f.metadata())?.ino() == m.ino(),
            "panel in use",
        )?;
        for entry in disk(fs::read_dir(dir))? {
            let p = disk(entry)?.path();
            check(
                matches!(
                    p.file_name().and_then(|v| v.to_str()),
                    Some("Detail.qml" | "live.xml" | "next.xml")
                ),
                "unexpected panel file",
            )?;
            identity(&p)?;
        }
        Ok(Self(f))
    }
    fn attach(&self) -> Result<()> {
        if mounted()? {
            return ours();
        }
        let dest = Path::new(TARGET);
        let before = identity(dest)?;
        let data = panel::compose(&text(TARGET)?)?;
        if Path::new(VIEW).exists() {
            check(
                sha(&raw(VIEW, 131072)?) == panel::EXPECTED,
                "stale panel differs",
            )?;
        } else {
            write_new(Path::new(VIEW), data.as_bytes())?;
        }
        check(
            identity(dest)? == before && !mounted()? && text(VIEW)? == data,
            "panel changed",
        )?;
        mount_bind(VIEW, TARGET).map_err(|_| "cannot attach HDMI panel")?;
        ours()
    }
    fn clean(&self) -> Result<()> {
        check(
            disk(self.0.metadata())?.ino() == disk(Path::new(DIR).symlink_metadata())?.ino(),
            "changed directory",
        )?;
        let directory = Path::new(DIR);
        for name in ["live.xml", "next.xml"] {
            let p = directory.join(name);
            if p.exists() {
                identity(&p)?;
                disk(fs::remove_file(p))?;
            }
        }
        if mounted()? {
            ours()?;
            unmount(TARGET, UnmountFlags::empty()).map_err(|_| "cannot retire HDMI panel")?;
        }
        if Path::new(VIEW).exists() {
            check(
                !mounted()? && sha(&raw(VIEW, 131072)?) == panel::EXPECTED,
                "unexpected panel file",
            )?;
            disk(fs::remove_file(VIEW))?;
        }
        disk(fs::remove_dir(DIR))
    }
}
impl Drop for Mount {
    fn drop(&mut self) {
        let _ = self.clean();
    }
}

#[derive(Default)]
struct Writer {
    sequence: u32,
    empty: bool,
}
impl Writer {
    fn publish(&mut self, dir: &Path, reading: Option<evidence::Reading>, time: u64) -> Result<()> {
        if self.empty && reading.is_none() {
            return Ok(());
        }
        self.sequence = self.sequence % 999_999_999 + 1;
        let (socket, mode) = reading.map_or((0, "NONE"), |v| (v.socket, v.mode));
        let content=format!("<audio><reading socket=\"{socket}\" mode=\"{mode}\" serial=\"{}\" observed=\"{time}\"/></audio>\n",self.sequence);
        let next = dir.join("next.xml");
        write_new(&next, content.as_bytes())?;
        disk(fs::rename(next, dir.join("live.xml")))?;
        self.empty = reading.is_none();
        Ok(())
    }
}

pub(in crate::device::launcher) struct Panel {
    sender: mpsc::SyncSender<(u64, u64)>,
    output: Arc<Mutex<Option<Writer>>>,
    _mount: Mount,
}
impl Panel {
    pub(in crate::device::launcher) fn start() -> Result<Self> {
        production()?;
        check(
            disk(std::env::current_exe())? == Layout::system().installed_exe(),
            "installed controller only",
        )?;
        let mount = Mount::lock(true)?;
        let mut writer = Writer::default();
        writer.publish(Path::new(DIR), None, 0)?;
        mount.attach()?;
        let (sender, rx) = mpsc::sync_channel::<(u64, u64)>(1);
        let output = Arc::new(Mutex::new(Some(writer)));
        let alias = output.clone();
        // No Luna request, app close, cache change or synchronous driver read
        // on the heartbeat. A slow observer loses a label, never a heartbeat.
        disk(
            std::thread::Builder::new()
                .stack_size(384 * 1024)
                .spawn(move || {
                    while let Ok((when, id)) = rx.recv() {
                        let value = if id != 0 && now().saturating_sub(when) < 500_000 {
                            evidence::read(id).ok()
                        } else {
                            None
                        };
                        let Ok(mut state) = alias.lock() else { break };
                        let Some(writer) = state.as_mut() else { break };
                        let time = SystemTime::now()
                            .duration_since(UNIX_EPOCH)
                            .unwrap_or_default()
                            .as_secs();
                        let fresh = value.filter(|_| now().saturating_sub(when) < 500_000);
                        if writer.publish(Path::new(DIR), fresh, time).is_err() {
                            break;
                        }
                    }
                }),
        )?;
        Ok(Self {
            sender,
            output,
            _mount: mount,
        })
    }
    pub(in crate::device::launcher) fn sample(&self, id: u64) {
        let _ = self.sender.try_send((now(), id));
    }
}
impl Drop for Panel {
    fn drop(&mut self) {
        if let Ok(mut state) = self.output.lock() {
            *state = None;
        }
    }
}

pub(super) fn cleanup() {
    // An interrupted process may leave its own verified bind in RAM.
    // Never take over from a live owner or a different overlay.
    if Path::new(DIR).exists() {
        drop(Mount::lock(false));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn atomic_updates_and_withdrawal() {
        let path = std::env::temp_dir().join(format!("badge-{}-{}", std::process::id(), now()));
        fs::create_dir(&path).unwrap();
        let mut out = Writer::default();
        let file = path.join("live.xml");
        out.publish(&path, None, 0).unwrap();
        let old = fs::metadata(&file).unwrap().ino();
        out.publish(&path, None, 1).unwrap();
        assert_eq!(old, fs::metadata(&file).unwrap().ino());
        for socket in 1..=4 {
            out.publish(
                &path,
                Some(evidence::Reading {
                    socket,
                    mode: "DTS_HD",
                }),
                1700000000,
            )
            .unwrap();
            let s = fs::read_to_string(&file).unwrap();
            assert!(s.contains(&format!("socket=\"{socket}\" mode=\"DTS_HD\"")));
            assert_eq!(
                fs::metadata(&file).unwrap().permissions().mode() & 0o777,
                0o444
            );
        }
        out.publish(&path, None, 2).unwrap();
        assert!(!fs::read_to_string(&file).unwrap().contains("DTS"));
        assert!(!path.join("next.xml").exists());
        fs::remove_file(file).unwrap();
        fs::remove_dir(path).unwrap();
    }
}
