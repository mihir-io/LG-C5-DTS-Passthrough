//! Only the boot-lab build recognizes the trial names. No parameters,
//! commands or paths are taken from environment variables or request files.
use super::*;
use sha2::{Digest, Sha256};
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};

const ROOT: &str = "/var/lib/webosbrew/c5-launcher";
const LOG: &str = "/tmp/c5-audio-trial";
const GUARD: &str = "/var/luna/preferences/webosbrew_failsafe";
const FIRST: &str = "/var/lib/webosbrew/init.d/41-c5-audio-pair";
const LAST: &str = "/var/lib/webosbrew/init.d/41-c5-audio-final";

fn command(job: &Path) -> io::Result<&'static str> {
    match job.to_str() {
        Some("/var/lib/webosbrew/init.d/41-c5-audio-observe") => Ok("--c5-launch-observe"),
        Some("/var/lib/webosbrew/init.d/41-c5-audio-once") => Ok("--c5-launch-trial"),
        Some(FIRST | LAST) => Ok("--c5-launch-pair"),
        _ => Err(io::Error::other("unknown job")),
    }
}

// Keep one inode for the two starts. The first visit consumes the first
// name before launching. The second unlinks the last name. Neither job
// can create a receipt or renew a spent one.
fn take_start(path: &Path, image: &Path, uid: u32) -> io::Result<&'static str> {
    let first = Path::new(FIRST).file_name().expect("first name");
    if path.file_name() != Some(first) {
        consume(path, image, uid)?;
        return Ok("removed");
    }
    let dir = checked_parent(path, image, uid)?;
    let name = Path::new(LAST).file_name().expect("last name");
    let last = path.with_file_name(name);
    rustix::fs::renameat_with(&dir, first, &dir, name, rustix::fs::RenameFlags::NOREPLACE)?;
    dir.sync_all()?;
    if path.try_exists()? {
        return Err(io::Error::other("first trial name remains"));
    }
    checked_parent(&last, image, uid)?;
    Ok("final")
}

pub(super) fn launch(entered: u64) -> io::Result<()> {
    let path = std::env::current_exe()?;
    let mode = command(&path)?;
    let step = take_start(&path, Path::new("/proc/self/exe"), 0)?;
    let root = Path::new(ROOT);
    if std::env::args_os().len() != 1
        || rustix::fs::fstatfs(File::open("/tmp")?)?.f_type != 0x01021994
        || !Path::new(GUARD).try_exists()?
        || Path::new("/sys/module/earc_route").try_exists()?
    {
        return Err(io::Error::other("unexpected trial state"));
    }
    let mut out = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(LOG)?;
    writeln!(out, "job {entered} {step} {} {mode}", clock())?;
    let image = root.join("bin/c5-supervisor");
    for p in [root, &root.join("bin"), &image] {
        let m = p.symlink_metadata()?;
        if p.canonicalize()? != p
            || m.uid() != 0
            || m.mode() & 0o7777 != 0o700
            || if p == image {
                !m.is_file() || m.nlink() != 1 || !(1..=4_000_000).contains(&m.len())
            } else {
                !m.is_dir()
            }
        {
            return Err(io::Error::other("unsafe trial image"));
        }
    }
    let digest = format!("{:x}", Sha256::digest(fs::read(&image)?));
    if Some(digest.as_str()) != option_env!("C5_TRIAL_SHA256") {
        return Err(io::Error::other("trial identity"));
    }
    let child = Command::new(image)
        .arg(mode)
        .current_dir(root)
        .env_clear()
        .env("PATH", "/usr/sbin:/usr/bin:/sbin:/bin")
        .env("LANG", "C")
        .process_group(0)
        .stdin(Stdio::null())
        .stdout(Stdio::from(out.try_clone()?))
        .stderr(Stdio::from(out.try_clone()?))
        .spawn()?;
    writeln!(out, "controller {} {}", clock(), child.id())
}

#[test]
fn trial_names_are_distinct_and_exact() {
    for (suffix, mode) in [
        ("observe", "observe"),
        ("once", "trial"),
        ("pair", "pair"),
        ("final", "pair"),
    ] {
        let p = format!("/var/lib/webosbrew/init.d/41-c5-audio-{suffix}");
        assert_eq!(
            command(Path::new(&p)).unwrap(),
            format!("--c5-launch-{mode}")
        );
        assert!(command(Path::new(&(p + ".bak"))).is_err());
    }
    assert!(command(Path::new(JOB)).is_err());
    assert!(command(Path::new("/tmp/41-c5-audio-once")).is_err());
}

#[test]
fn pair_stops_after_two_entries_and_cannot_replace_another_job() {
    use std::os::unix::fs::DirBuilderExt;
    let dir = std::env::temp_dir().canonicalize().unwrap().join(format!(
        "c5-pair-{}-{}",
        std::process::id(),
        clock()
    ));
    fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
    let uid = rustix::process::geteuid().as_raw();
    let first = dir.join("41-c5-audio-pair");
    let last = dir.join("41-c5-audio-final");
    for p in [&first, &last] {
        OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o700)
            .open(p)
            .unwrap();
    }
    let original = first.metadata().unwrap().ino();
    let conflict = last.metadata().unwrap().ino();
    assert!(take_start(&first, &last, uid).is_err());
    assert!(take_start(&first, &first, uid).is_err());
    assert_eq!(last.metadata().unwrap().ino(), conflict);
    fs::remove_file(&last).unwrap();
    assert!(take_start(&first, &dir.join("missing"), uid).is_err());
    // An open descriptor keeps the same identity as /proc/self/exe
    // across the rename. This also exercises the post-sync comparison.
    use std::os::fd::AsRawFd;
    let handle = File::open(&first).unwrap();
    let image = std::path::PathBuf::from(format!("/proc/self/fd/{}", handle.as_raw_fd()));
    assert_eq!(take_start(&first, &image, uid).unwrap(), "final");
    assert!(!first.exists());
    assert_eq!(last.metadata().unwrap().ino(), original);
    assert!(take_start(&first, &image, uid).is_err());
    assert_eq!(take_start(&last, &image, uid).unwrap(), "removed");
    assert!(take_start(&last, &image, uid).is_err());
    fs::remove_dir(dir).unwrap();
}
