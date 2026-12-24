//! The supervisor never owns the durable permission. Its independent owner
//! serializes issuance, claim and retirement on the private directory inode.
use super::{Config, Cycle, Policy};
use rustix::fs::{self, AtFlags, Mode, OFlags, RenameFlags};
use std::fs::File;
use std::io::{self, Read, Write};
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

const PENDING: &str = "pending";
const ARMED: &str = "armed";
const SPENT: &str = "spent";
const OFF: &str = "disabled";
const RETURN: &str = "earc-restore";
const STOP: &str = "stop";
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
        self.dir.try_lock()?;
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
    pub(super) fn syslog_target(&self) -> Option<std::net::SocketAddrV4> {
        self.check_dir().ok()?;
        let (_, data) = self.entry(super::syslog::CONFIG).ok()??;
        super::syslog::endpoint(&data)
    }
    pub(super) fn configure_syslog(&self, arg: &str) -> io::Result<()> {
        self.check_dir()?;
        let name = super::syslog::CONFIG;
        if arg == "off" {
            return self.clear(name);
        }
        let target = super::syslog::endpoint(arg.as_bytes())
            .ok_or(io::Error::other("invalid syslog destination"))?;
        if self.syslog_target() == Some(target) {
            return Ok(());
        }
        // Change endpoints only after explicitly turning off the old one.
        self.create(name, format!("{target}\n").as_bytes())
    }
    // A request only withdraws authority, even if interrupted mid-write.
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
                let c = [Policy::PowerOn, Policy::FirstStream]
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
    // Called with a fresh lock, never by an active Lease. Keep the receipt
    // for inspection. A prior crash may have left LG advertising DTS.
    pub(super) fn reconcile(&self, restore: impl FnOnce() -> io::Result<()>) -> io::Result<bool> {
        let Some((phase, _)) = self.0.status()? else {
            return Ok(false);
        };
        if phase == ARMED && self.request()? != Request::Disable {
            return Ok(false);
        }
        restore()?;
        Ok(true)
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
    pub(super) fn unconfirmed(&self) -> bool {
        matches!(self.request(), Ok(Request::Run))
            && matches!(self.0.status(), Ok(Some((SPENT, _))))
    }
    pub(super) fn request(&self) -> io::Result<Request> {
        self.0.request()
    }
    pub(super) fn stopped_unloaded(&self) -> io::Result<()> {
        require(self.request()? != Request::Run)?;
        self.0.clear(STOP)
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
    pub(super) fn request(&self) -> io::Result<Request> {
        let d = &self.locked.0;
        require(d.status()? == Some((SPENT, self.config)))?;
        d.request()
    }
    // Only the owner reaches this after standby removal, audio health
    // checks and a live controller acknowledgement. No synthetic Stop
    // file can survive a crash or mask an intervening veto.
    pub(super) fn standby_exit(self) -> io::Result<()> {
        require(self.config.cycle == Cycle::Recurring && self.request()? == Request::Run)?;
        self.locked
            .0
            .transfer(SPENT, ARMED, self.config, |_| Ok(()))
    }
    // Called only after a requested, verified, quiet driver release. No
    // Drop implementation can rearm a crashed, timed-out, or killed owner.
    pub(super) fn clean_exit(self) -> io::Result<()> {
        let reason = self.request()?;
        require(reason != Request::Run)?;
        let d = &self.locked.0;
        d.clear(STOP)?;
        if reason == Request::Stop
            && self.config.cycle == Cycle::Recurring
            && d.request()? == Request::Run
        {
            d.transfer(SPENT, ARMED, self.config, |_| Ok(()))?;
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests;
