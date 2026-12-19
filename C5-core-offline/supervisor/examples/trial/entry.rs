//! Only the boot-lab build recognizes the two trial names. No parameters,
//! commands or paths are taken from environment variables or request files.
use super::*;
use sha2::{Digest, Sha256};
use std::os::unix::process::CommandExt;
use std::process::{Command, Stdio};

const ROOT: &str = "/var/lib/webosbrew/c5-launcher";
const LOG: &str = "/tmp/c5-audio-trial";
const GUARD: &str = "/var/luna/preferences/webosbrew_failsafe";

fn command(job: &Path) -> io::Result<&'static str> {
    match job.to_str() {
        Some("/var/lib/webosbrew/init.d/41-c5-audio-observe") => Ok("--c5-launch-observe"),
        Some("/var/lib/webosbrew/init.d/41-c5-audio-once") => Ok("--c5-launch-trial"),
        _ => Err(io::Error::other("unknown job")),
    }
}

pub(super) fn launch(entered: u64) -> io::Result<()> {
    let path = std::env::current_exe()?;
    let mode = command(&path)?;
    consume(&path, Path::new("/proc/self/exe"), 0)?;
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
    writeln!(out, "job {entered} removed {} {mode}", clock())?;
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
    for (suffix, mode) in [("observe", "observe"), ("once", "trial")] {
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
