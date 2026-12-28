use super::*;
use std::fs;
use std::os::unix::fs::DirBuilderExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicUsize, Ordering};

pub(super) struct Scratch(pub(super) PathBuf);
impl Scratch {
    pub(super) fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let p = std::env::temp_dir().join(format!(
            "c5-launch-test-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::DirBuilder::new().mode(0o700).create(&p).unwrap();
        Self(p.canonicalize().unwrap())
    }
    pub(super) fn open(&self) -> Store {
        Store::open(
            &self.0,
            "fixture-a".into(),
            rustix::process::geteuid().as_raw(),
        )
        .unwrap()
    }
    pub(super) fn lock(&self) -> Locked {
        self.open().lock().unwrap()
    }
    pub(super) fn arm(&self, c: Config) {
        self.lock().prepare(c, || Ok(())).unwrap()
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        fs::remove_dir_all(&self.0).unwrap()
    }
}
pub(super) fn config() -> Config {
    MANUAL
}
