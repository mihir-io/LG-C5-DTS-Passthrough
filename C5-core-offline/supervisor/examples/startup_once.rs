//! The default build is a timing control with no external commands.
//! The boot-lab build also supports pinned one-use and two-start trials.
#![forbid(unsafe_code)]
use rustix::time::{clock_gettime, ClockId};
use std::{
    fs::{self, File, OpenOptions},
    io::{self, Write},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    path::Path,
};

const JOB: &str = "/var/lib/webosbrew/init.d/41-c5-audio-timing";
const RECORD: &str = "/tmp/c5-audio-timing";
#[cfg(feature = "boot-lab")]
#[path = "trial/entry.rs"]
mod entry;
fn clock() -> u64 {
    let t = clock_gettime(ClockId::Boottime);
    t.tv_sec as u64 * 1_000_000 + t.tv_nsec as u64 / 1000
}

fn checked_parent(job: &Path, image: &Path, uid: u32) -> io::Result<File> {
    let m = job.symlink_metadata()?;
    let running = image.metadata()?;
    let parent = job
        .parent()
        .ok_or_else(|| io::Error::other("missing directory"))?;
    let dir = parent.symlink_metadata()?;
    if !(m.is_file()
        && m.nlink() == 1
        && m.uid() == uid
        && m.mode() & 0o7777 == 0o700
        && dir.is_dir()
        && dir.uid() == uid
        && dir.mode() & 0o022 == 0
        && parent.canonicalize()? == parent
        && (m.dev(), m.ino()) == (running.dev(), running.ino()))
    {
        return Err(io::Error::other("unexpected job"));
    }
    File::open(parent)
}
fn consume(job: &Path, image: &Path, uid: u32) -> io::Result<()> {
    let handle = checked_parent(job, image, uid)?;
    fs::remove_file(job)?;
    handle.sync_all()?;
    if job.try_exists()? {
        return Err(io::Error::other("job remains"));
    }
    Ok(())
}
fn record(path: &Path, entered: u64, consumed: u64, flag: bool) -> io::Result<()> {
    let mut f = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)?;
    writeln!(
        f,
        "entered_us={entered} consumed_us={consumed} homebrew_guard={flag}"
    )
}
fn main() -> io::Result<()> {
    let entered = clock();
    #[cfg(feature = "boot-lab")]
    if std::env::current_exe()? != Path::new(JOB) {
        return entry::launch(entered);
    }
    consume(Path::new(JOB), Path::new("/proc/self/exe"), 0)?;
    let consumed = clock();
    let tmp = File::open("/tmp")?;
    if rustix::fs::fstatfs(&tmp)?.f_type != 0x01021994 {
        return Err(io::Error::other("expected tmpfs"));
    }
    record(
        Path::new(RECORD),
        entered,
        consumed,
        Path::new("/var/luna/preferences/webosbrew_failsafe").try_exists()?,
    )
}
#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, DirBuilderExt};
    #[test]
    fn single_entry_and_exclusive_report() {
        let dir = std::env::temp_dir().canonicalize().unwrap().join(format!(
            "c5-startup-{}-{}",
            std::process::id(),
            clock()
        ));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        let uid = rustix::process::geteuid().as_raw();
        let (a, b, r) = (dir.join("job"), dir.join("other"), dir.join("result"));
        for file in [&a, &b] {
            OpenOptions::new()
                .create_new(true)
                .write(true)
                .mode(0o700)
                .open(file)
                .unwrap();
        }
        assert!(consume(&a, &b, uid).is_err());
        assert!(consume(&a, &a, uid + 1).is_err());
        fs::hard_link(&a, &r).unwrap();
        assert!(consume(&a, &a, uid).is_err());
        fs::remove_file(&r).unwrap();
        consume(&a, &a, uid).unwrap();
        assert!(consume(&a, &a, uid).is_err());
        symlink(&b, &a).unwrap();
        assert!(consume(&a, &b, uid).is_err());
        record(&r, 10, 12, true).unwrap();
        assert!(record(&r, 20, 21, false).is_err());
        assert_eq!(
            fs::read_to_string(&r).unwrap(),
            "entered_us=10 consumed_us=12 homebrew_guard=true\n"
        );
        for file in [a, b, r] {
            fs::remove_file(file).unwrap();
        }
        fs::remove_dir(dir).unwrap();
    }
}
