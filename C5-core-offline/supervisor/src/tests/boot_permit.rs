//! Linux lab only. No startup entry point, driver call, or TV path.
//! A private, already verified directory and a single offline issuer are
//! prerequisites. The issuer never arms a second trial during consumption.
use std::fs::{self, File};
use std::io::{self, ErrorKind, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

// Stand-in for a pinned installation, firmware, kernel and module identity.
const TRIAL: &[u8] = b"lab-only:v1:build-A:trial-1\n";

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicUsize = AtomicUsize::new(0);
        let dir = std::env::temp_dir().join(format!(
            "c5-permit-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::DirBuilder::new().mode(0o700).create(&dir).unwrap();
        Self(dir)
    }

    fn prepare(&self, bytes: &[u8]) {
        let mut f = File::create_new(self.0.join("once")).unwrap();
        f.write_all(bytes).unwrap();
        f.sync_all().unwrap();
        File::open(&self.0).unwrap().sync_all().unwrap();
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        for name in ["once", "spent"] {
            let _ = fs::remove_file(self.0.join(name));
        }
        let _ = fs::remove_dir(&self.0);
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
enum Point {
    BeforeClaim,
    Moved,
    Durable,
    Checked,
}

fn missing(p: &Path) -> io::Result<bool> {
    match fs::symlink_metadata(p) {
        Ok(_) => Ok(false),
        Err(e) if e.kind() == ErrorKind::NotFound => Ok(true),
        Err(e) => Err(e),
    }
}

// Only Ok(true) authorizes the hypothetical next stage. Errors and false
// both leave LG free to start. Never use an existing spent file as authority.
// The hook allows a test to interrupt a single step without a TV power test.
fn claim(
    dir: &Path,
    mut step: impl FnMut(Point) -> io::Result<()>,
    approved: impl FnOnce() -> bool,
) -> io::Result<bool> {
    let parent = File::open(dir)?;
    let once = dir.join("once");
    let spent = dir.join("spent");
    if !missing(&spent)? || missing(&once)? {
        return Ok(false);
    }
    let record = fs::symlink_metadata(&once)?;
    if !record.is_file() || record.nlink() != 1 {
        return Ok(false);
    }
    step(Point::BeforeClaim)?;
    // Same directory, one immutable source. Competing consumers cannot
    // both rename it. No writer may create a new record in this interval.
    fs::rename(&once, &spent)?;
    step(Point::Moved)?;
    parent.sync_all()?;
    step(Point::Durable)?;
    let saved = fs::symlink_metadata(&spent)?;
    if !missing(&once)?
        || (saved.dev(), saved.ino()) != (record.dev(), record.ino())
        || saved.len() != TRIAL.len() as u64
        || fs::read(&spent)? != TRIAL
    {
        return Ok(false);
    }
    step(Point::Checked)?;
    Ok(approved())
}

fn eligible(dir: &Path) -> bool {
    matches!(claim(dir, |_| Ok(()), || true), Ok(true))
}

#[test]
fn corrupt_missing_ambiguous_and_wrong_build_stay_off() {
    let scratch = Scratch::new();
    assert!(!eligible(&scratch.0));
    assert!(!eligible(&scratch.0.join("missing")));
    for contents in [
        b"".as_slice(),
        b"lab-only:v1",
        b"lab-only:v1:build-B:trial-1\n",
    ] {
        let scratch = Scratch::new();
        scratch.prepare(contents);
        assert!(!eligible(&scratch.0));
        assert!(!eligible(&scratch.0));
    }
    scratch.prepare(TRIAL);
    fs::write(scratch.0.join("spent"), b"hold").unwrap();
    assert!(!eligible(&scratch.0));
    assert_eq!(fs::read(scratch.0.join("spent")).unwrap(), b"hold");
    let alias = Scratch::new();
    std::os::unix::fs::symlink(scratch.0.join("once"), alias.0.join("once")).unwrap();
    assert!(!eligible(&alias.0));
}

#[test]
fn no_partial_claim_reaches_the_next_stage() {
    use Point::*;
    for stop in [BeforeClaim, Moved, Durable, Checked] {
        let s = Scratch::new();
        s.prepare(TRIAL);
        let outcome = claim(
            &s.0,
            |p| {
                if p == stop {
                    Err(io::Error::other("injected interruption"))
                } else {
                    Ok(())
                }
            },
            || panic!("reached driver boundary"),
        );
        assert!(outcome.is_err());
        // Process interruption preserves the current filesystem view.
        // Before a directory flush a power loss could also recover 'once'.
        assert_eq!(eligible(&s.0), stop == BeforeClaim);
        assert!(!eligible(&s.0));
    }
}

#[test]
fn veto_and_success_both_spend_the_trial() {
    for approval in [false, true] {
        let s = Scratch::new();
        s.prepare(TRIAL);
        let mut observed = Vec::new();
        let granted = claim(
            &s.0,
            |p| {
                observed.push(p);
                Ok(())
            },
            || approval,
        )
        .unwrap();
        assert_eq!(granted, approval);
        use Point::*;
        assert_eq!(observed, [BeforeClaim, Moved, Durable, Checked]);
        // No cleanup or shutdown signal. A fresh reader finds no permission.
        for _ in 0..3 {
            assert!(!eligible(&s.0));
        }
    }
}

#[test]
fn one_winner_even_if_startup_is_requested_concurrently() {
    let s = Scratch::new();
    s.prepare(TRIAL);
    let start = std::sync::Barrier::new(16);
    let winners = std::thread::scope(|scope| {
        let workers: Vec<_> = (0..16)
            .map(|_| {
                scope.spawn(|| {
                    start.wait();
                    eligible(&s.0)
                })
            })
            .collect();
        workers
            .into_iter()
            .map(|w| usize::from(w.join().unwrap()))
            .sum::<usize>()
    });
    assert_eq!(winners, 1);
    assert!(!eligible(&s.0));
}
