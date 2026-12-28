//! Serialize session activation and restoration. Old automatic receipts are
//! recognized solely so their owners can be disabled and removed.
use super::{Config, Cycle, Policy};
use rustix::fs::{self, AtFlags, Mode, OFlags, RenameFlags};
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};
mod wake;

const PENDING: &str = "pending";
const ARMED: &str = "armed";
const SPENT: &str = "spent";
const OFF: &str = "disabled";
const RETURN: &str = "earc-restore";
const STOP: &str = "stop";
const APP_DISABLE: &[u8] = b"app-disable\n";
const LIMIT: u64 = 512;

fn require(ok: bool) -> io::Result<()> {
    if ok {
        Ok(())
    } else {
        Err(io::Error::other("ambiguous launcher state"))
    }
}

#[derive(Clone, Copy, PartialEq, Debug)]
pub(super) enum Request {
    Run,
    Stop,
    Disable,
}
#[derive(Clone, Copy, PartialEq, Debug)]
pub(super) enum Boundary {
    BeforeRename,
    Renamed,
    Synced,
    Verified,
}

pub(super) struct Store {
    dir: File,
    path: PathBuf,
    build: String,
    uid: u32,
}
pub(in crate::device) struct Locked(Store);
impl Drop for Locked {
    fn drop(&mut self) {
        // A fork in another thread can temporarily duplicate the open file
        // description before exec closes CLOEXEC descriptors. End the lock
        // explicitly so that child cannot prolong a completed transaction.
        // This does not write, restore or rearm the permission.
        let _ = self.0.dir.unlock();
    }
}
pub(super) struct Lease {
    locked: Locked,
    config: Config,
}

impl Store {
    pub(super) fn open(path: &Path, build: String, uid: u32) -> io::Result<Self> {
        require(path.is_absolute())?;
        let d = fs::open(
            path,
            OFlags::DIRECTORY | OFlags::RDONLY | OFlags::NOFOLLOW | OFlags::CLOEXEC,
            Mode::empty(),
        )?;
        let s = Self {
            dir: d.into(),
            path: path.to_owned(),
            build,
            uid,
        };
        s.check_dir()?;
        Ok(s)
    }
    fn check_dir(&self) -> io::Result<()> {
        let m = self.dir.metadata()?;
        let named = self.path.symlink_metadata()?;
        require(
            m.is_dir()
                && m.uid() == self.uid
                && m.mode() & 0o7777 == 0o700
                && self.path.canonicalize()? == self.path
                && named.is_dir()
                && (named.dev(), named.ino()) == (m.dev(), m.ino())
                && m.nlink() > 0,
        )
    }
    pub(super) fn durable(&self) -> io::Result<()> {
        // Allow only the ext-family filesystem qualified for the first trial.
        require(fs::fstatfs(&self.dir)?.f_type == 0xef53)?;
        self.dir.sync_all()
    }
    // Status readers may sample the same store several times. Never
    // retain a lock between samples or while preparing an HDMI panel.
    pub(super) fn busy(&self) -> io::Result<bool> {
        self.check_dir()?;
        match self.dir.try_lock().map_err(io::Error::from) {
            Ok(()) => self.dir.unlock().map(|()| false),
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => Ok(true),
            Err(e) => Err(e),
        }
    }
    pub(super) fn lock(self) -> io::Result<Locked> {
        self.lock_for_release(Duration::ZERO)
    }
    // Only the foreground stop may wait for the current owner. Each
    // retry is a nonblocking flock, never a new stop or a TV query.
    pub(super) fn lock_for_release(self, budget: Duration) -> io::Result<Locked> {
        let start = Instant::now();
        loop {
            match self.dir.try_lock().map_err(io::Error::from) {
                Ok(()) => break,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    let left = budget.saturating_sub(start.elapsed());
                    if left.is_zero() {
                        return Err(e);
                    }
                    std::thread::sleep(left.min(Duration::from_millis(20)));
                }
                Err(e) => return Err(e),
            }
        }
        self.check_dir()?;
        Ok(Locked(self))
    }
    fn entry(&self, key: &str) -> io::Result<Option<(u64, Vec<u8>)>> {
        let stat = match fs::statat(&self.dir, key, AtFlags::SYMLINK_NOFOLLOW) {
            Err(rustix::io::Errno::NOENT) => return Ok(None),
            other => other?,
        };
        require(fs::FileType::from_raw_mode(stat.st_mode) == fs::FileType::RegularFile)?;
        let mut f = File::from(fs::openat(
            &self.dir,
            key,
            OFlags::RDONLY | OFlags::CLOEXEC | OFlags::NOFOLLOW | OFlags::NONBLOCK,
            Mode::empty(),
        )?);
        let m = f.metadata()?;
        require(
            m.is_file()
                && m.uid() == self.uid
                && m.mode() & 0o7777 == 0o600
                && m.nlink() == 1
                && m.dev() == self.dir.metadata()?.dev()
                && m.len() <= LIMIT
                && m.ino() == stat.st_ino,
        )?;
        let mut data = vec![];
        Read::by_ref(&mut f)
            .take(LIMIT + 1)
            .read_to_end(&mut data)?;
        require(data.len() as u64 == m.len())?;
        Ok(Some((m.ino(), data)))
    }
    fn create(&self, key: &str, bytes: &[u8]) -> io::Result<()> {
        self.check_dir()?;
        let mut f = File::from(fs::openat(
            &self.dir,
            key,
            OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL | OFlags::CLOEXEC | OFlags::NOFOLLOW,
            Mode::RUSR | Mode::WUSR,
        )?);
        f.write_all(bytes)?;
        f.sync_all()?;
        self.dir.sync_all()?;
        require(self.entry(key)?.is_some_and(|(_, b)| b == bytes))
    }
    fn clear(&self, key: &str) -> io::Result<()> {
        if self.entry(key)?.is_some() {
            fs::unlinkat(&self.dir, key, AtFlags::empty())?;
            self.dir.sync_all()?;
        }
        Ok(())
    }
    pub(super) fn request(&self) -> io::Result<Request> {
        self.check_dir()?;
        if self.entry(OFF)?.is_some() || self.entry(RETURN)?.is_some() {
            return Ok(Request::Disable);
        }
        if self.entry(STOP)?.is_some() {
            return Ok(Request::Stop);
        }
        Ok(Request::Run)
    }
    // Diagnostics are optional. Their presence, absence or contents never
    // enter request(), status(), ready() or permission transfers.
    // The original single-line address remains an enabled destination.
    // A paused destination is never returned to the packet sender.
    pub(super) fn syslog_settings(&self) -> io::Result<Option<(std::net::SocketAddrV4, bool)>> {
        self.check_dir()?;
        let Some((_, data)) = self.entry(super::syslog::CONFIG)? else {
            return Ok(None);
        };
        let paused = data.strip_prefix(b"off ");
        let addr = super::syslog::endpoint(paused.unwrap_or(&data))
            .ok_or(io::Error::other("invalid saved syslog endpoint"))?;
        Ok(Some((addr, paused.is_none())))
    }
    pub(super) fn syslog_target(&self) -> Option<std::net::SocketAddrV4> {
        self.syslog_settings()
            .ok()
            .flatten()
            .filter(|(_, on)| *on)
            .map(|(addr, _)| addr)
    }
    pub(super) fn configure_syslog(&self, arg: &str) -> io::Result<()> {
        use super::syslog::{CONFIG, STAGED};
        self.check_dir()?;
        // The installer lock serializes writers. A failed write leaves the old
        // configuration intact. The worker only ever opens the final name.
        if arg == "off" {
            self.clear(STAGED)?;
            return self.clear(CONFIG);
        }
        let old = self.syslog_settings()?;
        let (address, enabled) = if arg == "pause" {
            let Some((addr, _)) = old else { return Ok(()) };
            (addr, false)
        } else {
            let (op, raw) = ["save", "switch", "start"]
                .into_iter()
                .find_map(|op| arg.strip_prefix(op)?.strip_prefix(':').map(|s| (op, s)))
                .unwrap_or(("cli", arg));
            let addr = super::syslog::endpoint(raw.as_bytes())
                .filter(|a| a.to_string() == raw)
                .ok_or(io::Error::other("invalid syslog destination"))?;
            let active = old.is_some_and(|(_, on)| on);
            match op {
                "save" => require(!active)?,
                "switch" => require(active)?,
                "start" => require(old == Some((addr, false)))?,
                _ => require(!active || old == Some((addr, true)))?,
            }
            (addr, op != "save")
        };
        let expected = Some((address, enabled));
        if old == expected {
            return Ok(());
        }
        self.clear(STAGED)?;
        let prefix = if enabled { "" } else { "off " };
        self.create(STAGED, format!("{prefix}{address}\n").as_bytes())?;
        require(self.syslog_settings()? == old)?;
        fs::renameat(&self.dir, STAGED, &self.dir, CONFIG)?;
        self.dir.sync_all()?;
        require(self.syslog_settings()? == expected)
    }
    // A request only withdraws authority, even if interrupted mid-write.
    // An app command also gives the owning worker permission to interrupt
    // playback. Never infer that from an automatic or partial stop marker.
    pub(super) fn disable_from_app(&self) -> io::Result<()> {
        self.check_dir()?;
        match self.entry(OFF)? {
            None => self.create(OFF, APP_DISABLE),
            Some((_, bytes)) if bytes == APP_DISABLE => Ok(()),
            // A failed boot may already own OFF. Leave that veto in place
            // and use the existing second stop file for a manual takeover.
            Some(_) if self.entry(STOP)?.is_none() => self.create(STOP, APP_DISABLE),
            Some(_) => self.dir.sync_all(),
        }
    }

    pub(super) fn signal(&self, stop: Request) -> io::Result<()> {
        let key = match stop {
            Request::Stop => STOP,
            Request::Disable => OFF,
            Request::Run => return Err(io::Error::other("bad request")),
        };
        if self.entry(key)?.is_some() {
            return self.dir.sync_all();
        }
        self.create(key, b"1\n")
    }
    fn bytes(&self, c: Config) -> Vec<u8> {
        let body = format!(
            "c5-v1 {} {} {}\n",
            self.build,
            c.policy.name(),
            c.cycle.name()
        );
        format!("{body}{}\n", super::sha(body.as_bytes())).into_bytes()
    }
    pub(super) fn status(&self) -> io::Result<Option<(&'static str, Config)>> {
        self.check_dir()?;
        let mut result = None;
        for key in [PENDING, ARMED, SPENT] {
            if let Some((_, data)) = self.entry(key)? {
                require(result.is_none())?;
                let c = [Policy::Manual, Policy::PowerOn, Policy::FirstStream]
                    .into_iter()
                    .flat_map(|policy| {
                        [Cycle::Once, Cycle::Recurring].map(|cycle| Config { policy, cycle })
                    })
                    .find(|c| self.bytes(*c) == data)
                    .ok_or(io::Error::other("invalid or stale permission"))?;
                result = Some((key, c));
            }
        }
        Ok(result)
    }
    fn transfer(
        &self,
        from: &str,
        to: &'static str,
        c: Config,
        mut at: impl FnMut(Boundary) -> io::Result<()>,
    ) -> io::Result<()> {
        require(self.status()? == Some((from, c)) && self.request()? == Request::Run)?;
        let original = self
            .entry(from)?
            .ok_or(io::Error::other("missing permission"))?;
        require(original.1 == self.bytes(c))?;
        at(Boundary::BeforeRename)?;
        fs::renameat_with(&self.dir, from, &self.dir, to, RenameFlags::NOREPLACE)?;
        at(Boundary::Renamed)?;
        self.dir.sync_all()?;
        at(Boundary::Synced)?;
        require(self.entry(to)? == Some(original) && self.status()? == Some((to, c)))?;
        at(Boundary::Verified)?;
        require(self.request()? == Request::Run)
    }
}
impl Locked {
    // A pending eARC check is a veto, never permission to start the driver.
    // Only the foreground restore writes it, immediately before a return-port
    // update. The installation lock and this directory lock serialize retries.
    pub(in crate::device) fn return_check(&self) -> io::Result<Option<Vec<u8>>> {
        self.0.check_dir()?;
        Ok(self.0.entry(RETURN)?.map(|(_, bytes)| bytes))
    }
    pub(in crate::device) fn begin_return(&self, data: &[u8]) -> io::Result<()> {
        require(!data.is_empty() && data.len() <= LIMIT as usize)?;
        self.0.create(RETURN, data)
    }
    pub(in crate::device) fn finish_return(&self, expected: &[u8]) -> io::Result<()> {
        require(self.return_check()?.as_deref() == Some(expected))?;
        self.0.clear(RETURN)
    }

    // Record ownership *before* asking LG to change its one model key. A
    // partial setup cannot authorize a driver. Only explicit retirement can
    // discard the receipt after verification of the original setting.
    pub(super) fn prepare(
        &self,
        c: Config,
        enable: impl FnOnce() -> io::Result<()>,
    ) -> io::Result<()> {
        require(self.0.status()?.is_none() && self.request()? == Request::Run)?;
        self.0.create(PENDING, &self.0.bytes(c))?;
        enable()?;
        self.0.transfer(PENDING, ARMED, c, |_| Ok(()))
    }
    pub(super) fn retire(&self, restore: impl FnOnce() -> io::Result<()>) -> io::Result<()> {
        require(self.request()? == Request::Disable)?;
        if let Some((key, c)) = self.0.status()? {
            restore()?;
            require(self.return_check()?.is_none() && self.0.status()? == Some((key, c)))?;
            self.0.clear(key)?;
        }
        require(self.return_check()?.is_none())?;
        self.0.clear(STOP)?;
        self.0.clear(OFF)
    }
    pub(super) fn ready(&self) -> io::Result<Option<Config>> {
        if self.request()? != Request::Run {
            return Ok(None);
        }
        Ok(match self.0.status()? {
            Some((ARMED, c)) => Some(c),
            _ => None,
        })
    }
    #[cfg(test)]
    pub(super) fn unconfirmed(&self) -> bool {
        matches!(self.request(), Ok(Request::Run))
            && matches!(self.0.status(), Ok(Some((SPENT, _))))
    }
    pub(super) fn request(&self) -> io::Result<Request> {
        self.0.request()
    }

    pub(super) fn resume_manual(&self) -> io::Result<()> {
        require(self.request()? == Request::Run)?;
        if self.0.status()? == Some((SPENT, super::MANUAL)) {
            self.0.transfer(SPENT, ARMED, super::MANUAL, |_| Ok(()))?;
        }
        require(self.ready()? == Some(super::MANUAL))
    }
    pub(super) fn claim(
        self,
        c: Config,
        at: impl FnMut(Boundary) -> io::Result<()>,
    ) -> io::Result<Lease> {
        self.0.transfer(ARMED, SPENT, c, at)?;
        Ok(Lease {
            locked: self,
            config: c,
        })
    }
}
impl Lease {
    pub(super) fn manual_disable(&self) -> io::Result<bool> {
        if self.request()? != Request::Disable {
            return Ok(false);
        }
        let d = &self.locked.0;
        let Some((_, off)) = d.entry(OFF)? else {
            return Ok(false);
        };
        Ok(off == APP_DISABLE || d.entry(STOP)?.is_some_and(|(_, v)| v == APP_DISABLE))
    }

    pub(super) fn cancel_boot(&self) -> io::Result<()> {
        self.locked.0.signal(Request::Disable)
    }
    pub(super) fn rollback_boot(&self) -> io::Result<()> {
        self.locked
            .retire(|| super::app::restore_boot(&self.locked))
    }
    pub(super) fn request(&self) -> io::Result<Request> {
        let d = &self.locked.0;
        require(d.status()? == Some((SPENT, self.config)))?;
        d.request()
    }
    #[cfg(test)]
    pub(super) fn clean_exit(self) -> io::Result<()> {
        require(self.request()? != Request::Run)
    }
}
#[cfg(test)]
mod tests;
