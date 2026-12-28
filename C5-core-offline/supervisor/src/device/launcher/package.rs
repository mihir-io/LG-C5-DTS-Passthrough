//! Only the private installed pair can start the manual worker.
use super::*;
use std::path::Path;

const APP: &str = "c5-supervisor";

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

fn read_pair(dir: &Path, uid: u32, expected: &str, image: &str) -> Result<()> {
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
    Ok(())
}

fn installed() -> Result<()> {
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
    installed()
}
