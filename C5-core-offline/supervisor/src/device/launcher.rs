//! Manual and optional Homebrew activation share one polling worker.
use super::*;
use driver::late::local::startup;
use guard::{receive, say};
pub(super) use state::Locked;
use state::{Request, Store};
use std::os::unix::fs::MetadataExt;
pub(super) mod app;
mod package;
mod polling;
pub(super) mod syslog;
pub(super) mod trace;
use trace::Event as Milestone;
mod state;
#[cfg(test)]
mod tests;

// Read the older receipts for removal only.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Policy {
    Manual,
    PowerOn,
    FirstStream,
}
impl Policy {
    fn name(self) -> &'static str {
        match self {
            Self::Manual => "manual",
            Self::PowerOn => "power-on",
            Self::FirstStream => "first-stream",
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Cycle {
    Once,
    Recurring,
}
impl Cycle {
    fn name(self) -> &'static str {
        match self {
            Self::Once => "once",
            Self::Recurring => "recurring",
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Config {
    policy: Policy,
    cycle: Cycle,
}
const MANUAL: Config = Config {
    policy: Policy::Manual,
    cycle: Cycle::Once,
};
fn disk<T>(r: std::io::Result<T>) -> Result<T> {
    r.map_err(|_| "launcher lock or state check failed")
}

// Avoid extending an advisory lock through a concurrent fork before exec.
struct Exclusive(std::fs::File);
impl Drop for Exclusive {
    fn drop(&mut self) {
        let _ = self.0.unlock();
    }
}
fn store() -> Result<Store> {
    let path = disk(std::env::current_dir())?;
    check(
        path.file_name().is_some_and(|s| s == "c5-launcher")
            && rustix::process::geteuid().is_root(),
        "launcher directory",
    )?;
    store_for(&path, &raw("/proc/self/exe", 4_000_000)?)
}
fn store_for(path: &std::path::Path, bytes: &[u8]) -> Result<Store> {
    let build = format!("33.31.69:{}:{}", driver::IMAGE, sha(bytes));
    let d = disk(Store::open(path, build, 0))?;
    disk(d.durable())?;
    Ok(d)
}
fn model_ok(enabled: bool) -> Result<()> {
    let (name, digest) = if enabled {
        (profile::TRIAL, profile::CHANGED)
    } else {
        ("TrueHD", FACTORY)
    };
    check(
        model()? == name && database()? == [DB, digest] && owner()? == 0 && absent()?,
        "model or driver changed",
    )
}
fn restore_model() -> std::io::Result<()> {
    app::restore_installed()
}
fn restore(locked: &Locked) -> Result<()> {
    disk(locked.retire(restore_model))
}
fn prepare(c: Config) -> Result<()> {
    let state = store()?;
    let locked = disk(state.lock())?;
    driver::references()?;
    package::verify()?;
    model_ok(false)?;
    disk(locked.prepare(c, || {
        profile::to_model(true)
            .and_then(|_| model_ok(true))
            .map_err(std::io::Error::other)
    }))
}
