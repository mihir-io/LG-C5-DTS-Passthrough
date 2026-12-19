//! The installed pair stays in the private package. Only the independent
//! owner runs from tmpfs. No searching PATH or accepting an executable path.
use super::*;
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

const APP: &str = "c5-supervisor";
struct Pair {
    app: Vec<u8>,
    module: Vec<u8>,
}

pub(super) fn private_file(path: &Path, uid: u32, limit: u64, exec: bool) -> Result<Vec<u8>> {
    let m = disk(path.symlink_metadata())?;
    check(
        m.is_file()
            && m.nlink() == 1
            && m.uid() == uid
            && m.mode() & 0o7077 == 0
            && (!exec || m.mode() & 0o100 != 0)
            && (1..=limit).contains(&m.len()),
        "invalid package file",
    )?;
    raw(path.to_str().ok_or("non-UTF8 package path")?, limit)
}

fn read_pair(dir: &Path, uid: u32, expected: &str, image: &str) -> Result<Pair> {
    let m = disk(dir.symlink_metadata())?;
    check(
        m.is_dir()
            && m.uid() == uid
            && m.mode() & 0o7777 == 0o700
            && disk(dir.canonicalize())? == dir,
        "invalid package location",
    )?;
    let app = private_file(&dir.join(APP), uid, 4_000_000, true)?;
    let module = private_file(&dir.join(driver::DRIVER), uid, 2_000_000, false)?;
    check(
        sha(&app) == expected && sha(&module) == image,
        "package mismatch",
    )?;
    Ok(Pair { app, module })
}

fn installed() -> Result<Pair> {
    let dir = disk(std::env::current_dir())?.join("bin");
    check(
        disk(std::env::current_exe())? == dir.join(APP),
        "unexpected launcher location",
    )?;
    read_pair(
        &dir,
        0,
        &sha(&raw("/proc/self/exe", 4_000_000)?),
        driver::IMAGE,
    )
}
pub(super) fn verify() -> Result<()> {
    installed().map(drop)
}

pub(in crate::device) struct Stage {
    dir: PathBuf,
    identity: (u64, u64),
}
impl Stage {
    #[cfg(feature = "boot-lab")]
    pub(super) fn lab() -> Result<Self> {
        system()?;
        let pair = read_pair(
            &disk(std::env::current_dir())?,
            0,
            &sha(&raw("/proc/self/exe", 4_000_000)?),
            driver::IMAGE,
        )?;
        Self::copy(&pair, Path::new("/tmp"), 0)
    }
    pub(super) fn prepare() -> Result<Self> {
        system()?;
        Self::copy(&installed()?, Path::new("/tmp"), 0)
    }
    fn copy(pair: &Pair, root: &Path, uid: u32) -> Result<Self> {
        let dir = root.join(format!("c5-rust.launch-{}-{}", std::process::id(), now()));
        disk(fs::DirBuilder::new().mode(0o700).create(&dir))?;
        let m = disk(dir.symlink_metadata())?;
        let stage = Self {
            dir,
            identity: (m.dev(), m.ino()),
        };
        for (name, bytes, mode) in [
            (APP, &pair.app, 0o700),
            (driver::DRIVER, &pair.module, 0o600),
        ] {
            let mut out = disk(
                OpenOptions::new()
                    .write(true)
                    .create_new(true)
                    .mode(mode)
                    .open(stage.dir.join(name)),
            )?;
            disk(out.write_all(bytes))?;
        }
        read_pair(&stage.dir, uid, &sha(&pair.app), &sha(&pair.module))?;
        Ok(stage)
    }
    pub(in crate::device) fn worker(&self) -> PathBuf {
        self.dir.join(APP)
    }
}
impl Drop for Stage {
    fn drop(&mut self) {
        if self
            .dir
            .symlink_metadata()
            .is_ok_and(|m| m.is_dir() && (m.dev(), m.ino()) == self.identity)
        {
            for name in [APP, driver::DRIVER] {
                let _ = fs::remove_file(self.dir.join(name));
            }
            let _ = fs::remove_dir(&self.dir);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::device::launcher::tests::Scratch;
    #[test]
    fn temporary_pair_requires_exact_bytes_and_private_files() {
        let dir = Scratch::new();
        let uid = rustix::process::geteuid().as_raw();
        let pair = Pair {
            app: b"fixture application".to_vec(),
            module: b"fixture data".to_vec(),
        };
        let staged = Stage::copy(&pair, &dir.0, uid).unwrap();
        let app = staged.worker();
        let read = || {
            read_pair(
                app.parent().unwrap(),
                uid,
                &sha(&pair.app),
                &sha(&pair.module),
            )
        };
        assert!(read().is_ok());
        let alias = dir.0.join("alias");
        fs::hard_link(&app, &alias).unwrap();
        assert!(read().is_err());
        fs::remove_file(alias).unwrap();
        fs::write(&app, b"replacement").unwrap();
        assert!(read().is_err());
        fs::remove_file(&app).unwrap();
        std::os::unix::fs::symlink("other", &app).unwrap();
        assert!(read().is_err());
        drop(staged);
        assert!(!app.parent().unwrap().exists());
        assert!(dir.0.exists());
    }
}
