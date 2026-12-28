//! A private immutable release pair plus a second copy of the same Rust
//! executable for Homebrew run-parts. No generated scripts or arbitrary paths.
use super::*;
use rustix::fs::{renameat_with, RenameFlags, CWD};
use std::fs::{self, File, OpenOptions};
use std::io::Write;
use std::os::unix::fs::{DirBuilderExt, OpenOptionsExt};
use std::path::{Path, PathBuf};

pub(super) const APP: &str = "c5-supervisor";
const ENTRY: &str = "41-c5-dts";
const STAGED: &str = ".c5-dts-staging";
const PENDING_JOB: &str = "startup";
const MANIFEST: &str = "installation.json";
const MANIFEST_LIMIT: u64 = 8192;
pub(super) struct Layout {
    base: PathBuf,
    pub(super) root: PathBuf,
    pub(super) job: PathBuf,
    uid: u32,
    image: String,
}
pub(super) struct Pair {
    pub app: Vec<u8>,
    pub module: Vec<u8>,
}

fn exists(p: &Path) -> Result<bool> {
    match p.symlink_metadata() {
        Ok(_) => Ok(true),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        _ => Err("unreadable path"),
    }
}
fn dir(p: &Path, uid: u32, private: bool) -> Result<File> {
    let m = disk(p.symlink_metadata())?;
    check(
        m.is_dir()
            && m.uid() == uid
            && m.mode() & 0o022 == 0
            && (!private || (m.mode() & 0o7777) == 0o700)
            && disk(p.canonicalize())? == p,
        "untrusted directory",
    )?;
    disk(File::open(p))
}
fn empty_except(p: &Path, names: &[&str]) -> Result<()> {
    for entry in disk(fs::read_dir(p))? {
        check(
            disk(entry)?
                .file_name()
                .to_str()
                .is_some_and(|v| names.contains(&v)),
            "unrecognized package member",
        )?;
    }
    Ok(())
}
fn publish(from: &Path, to: &Path) -> Result<()> {
    disk(renameat_with(CWD, from, CWD, to, RenameFlags::NOREPLACE).map_err(Into::into))?;
    for p in [from, to] {
        disk(disk(File::open(p.parent().ok_or("missing parent")?))?.sync_all())?;
    }
    Ok(())
}
fn write_once(p: &Path, data: &[u8], mode: u32) -> Result<()> {
    let mut f = disk(
        OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(mode)
            .open(p),
    )?;
    disk(f.write_all(data))?;
    disk(f.sync_all())
}
fn mkdir(p: &Path) -> Result<()> {
    disk(fs::DirBuilder::new().mode(0o700).create(p))
}
pub(super) fn source() -> Result<Pair> {
    let exe = disk(std::env::current_exe())?;
    let p = exe.parent().ok_or("source")?;
    dir(p, 0, true)?;
    check(exe.ends_with(APP), "wrong application")?;
    let pair = Pair {
        app: package::private_file(&exe, 0, 4_000_000, true)?,
        module: package::private_file(&p.join(driver::DRIVER), 0, 2_000_000, false)?,
    };
    check(
        pair.app == raw("/proc/self/exe", 4_000_000)? && sha(&pair.module) == driver::IMAGE,
        "wrong release pair",
    )?;
    Ok(pair)
}
impl Layout {
    pub(super) fn system() -> Self {
        Self::new(Path::new(BASE), 0, driver::IMAGE.to_owned())
    }
    fn new(p: &Path, uid: u32, image: String) -> Self {
        Self {
            base: p.into(),
            root: p.join("c5-launcher"),
            job: p.join("init.d").join(ENTRY),
            uid,
            image,
        }
    }
    pub(super) fn lock(&self) -> Result<Exclusive> {
        let f = dir(&self.base, self.uid, false)?;
        if exists(&self.job)? {
            let hooks = dir(&self.base.join("init.d"), self.uid, false)?;
            check(
                disk(f.metadata())?.dev() == disk(hooks.metadata())?.dev(),
                "legacy job filesystem",
            )?;
        }
        check(
            f.try_lock().is_ok(),
            "installer busy or different filesystem",
        )?;
        Ok(Exclusive(f))
    }
    pub(super) fn present(&self) -> Result<bool> {
        exists(&self.root)
    }
    pub(super) fn residual(&self) -> Result<bool> {
        Ok(exists(&self.job)? || exists(&self.base.join(STAGED))?)
    }
    // Reconstruct with compiled names. A receipt is evidence of ownership,
    // never a list of commands, executable names or deletion targets to trust.
    fn previous_manifest(&self, app: &[u8], original: &str) -> Value {
        let app_hash = sha(app);
        json!({
            "schema":"c5-dts-install-v2","firmware":"33.31.69",
            "directories":["c5-launcher","c5-launcher/bin"],
            "receipt":"c5-launcher/installation.json",
            "files":[
              {"path":"c5-launcher/bin/c5-supervisor","sha256":app_hash,"mode":"0700"},
              {"path":"c5-launcher/bin/earc_route-5.4.ko","sha256":self.image,"mode":"0600"}
            ],
            "createdOnly":true,
            "optionalDiagnostics": ["c5-launcher/syslog.conf","c5-launcher/syslog.pending"],
            "runtime":{"owner":"c5-supervisor","module":"earc_route","temporaryDiagnostics":"/tmp/c5-dts-debug/trace"},
            "activation":{"stateFiles":["pending","armed","spent","stop","disabled","earc-restore"],
                "setting":"tv.model.edidType","before":original,"enabled":profile::TRIAL,
                "verifyOriginalOnUninstall":true,
                "beforeSha256":FACTORY,"enabledSha256":profile::CHANGED}
        })
    }
    pub(super) fn manifest(&self, app: &[u8], original: &str) -> Value {
        let mut m = self.previous_manifest(app, original);
        m["schema"] = json!("c5-dts-install-v3");
        m["optionalStartup"] = json!({"path":"init.d/41-c5-dts","mode":"0700","sha256":sha(app)});
        m
    }
    fn verify_manifest(&self, root: &Path, app: &[u8]) -> Result<String> {
        let path = root.join(MANIFEST);
        let m = disk(path.symlink_metadata())?;
        let raw = package::private_file(&path, self.uid, MANIFEST_LIMIT, false)?;
        let saved =
            serde_json::from_slice::<Value>(&raw).map_err(|_| "invalid installation receipt")?;
        let original = saved["activation"]["before"]
            .as_str()
            .ok_or("missing original model")?;
        let expected = self.manifest(app, original);
        // Exact pre-0.1.17 receipts still own their original installation.
        let v2 = self.previous_manifest(app, original);
        let mut single = v2.clone();
        single["optionalDiagnostics"] = json!(["c5-launcher/syslog.conf"]);
        let mut with_hook = single.clone();
        with_hook["schema"] = json!("c5-dts-install-v1");
        with_hook["files"]
            .as_array_mut()
            .unwrap()
            .push(json!({"path":"init.d/41-c5-dts","sha256":sha(app),"mode":"0700"}));
        let mut previous = with_hook.clone();
        previous
            .as_object_mut()
            .unwrap()
            .remove("optionalDiagnostics");
        let mut legacy = previous.clone();
        legacy["activation"]["stateFiles"] =
            json!(["pending", "armed", "spent", "stop", "disabled"]);
        check(
            m.mode() & 0o7777 == 0o600
                && original == "TrueHD"
                && (raw == expected.to_string().as_bytes()
                    || raw == v2.to_string().as_bytes()
                    || raw == single.to_string().as_bytes()
                    || raw == with_hook.to_string().as_bytes()
                    || raw == previous.to_string().as_bytes()
                    || raw == legacy.to_string().as_bytes()),
            "installation receipt missing or changed",
        )?;
        Ok(original.to_owned())
    }
    pub(super) fn original(&self, app: &[u8]) -> Result<String> {
        self.verify_manifest(&self.root, app)
    }
    pub(super) fn installed_release(&self) -> Result<Vec<u8>> {
        dir(&self.root, self.uid, true)?;
        dir(&self.root.join("bin"), self.uid, true)?;
        let bytes = self.read_job(&self.installed_exe())?;
        self.verify_manifest(&self.root, &bytes)?;
        Ok(bytes)
    }
    pub(super) fn installed_exe(&self) -> PathBuf {
        self.root.join("bin").join(APP)
    }
    fn read_job(&self, path: &Path) -> Result<Vec<u8>> {
        check(
            disk(path.symlink_metadata())?.mode() & 0o7777 == 0o700,
            "application mode changed",
        )?;
        package::private_file(path, self.uid, 4_000_000, true)
    }
    fn verify_job(&self, path: &Path, app: &[u8]) -> Result<()> {
        check(self.read_job(path)? == app, "startup job mismatch")
    }
    fn verify_module(&self, path: &Path) -> Result<()> {
        check(
            disk(path.symlink_metadata())?.mode() & 0o7777 == 0o600
                && sha(&package::private_file(path, self.uid, 2_000_000, false)?) == self.image,
            "driver mismatch",
        )
    }
    fn verify_pair(&self, p: &Path, app: &[u8]) -> Result<()> {
        dir(p, self.uid, true)?;
        self.verify_manifest(p, app)?;
        let bin = p.join("bin");
        dir(&bin, self.uid, true)?;
        self.verify_job(&bin.join(APP), app)?;
        self.verify_module(&bin.join(driver::DRIVER))
    }

    pub(super) fn verify(&self, app: &[u8]) -> Result<()> {
        self.verify_pair(&self.root, app)?;
        self.hook(app)?;
        check(
            disk(fs::read(self.root.join(MANIFEST)))?
                == self.manifest(app, "TrueHD").to_string().as_bytes(),
            "remove previous startup installation",
        )
    }
    pub(super) fn hook(&self, app: &[u8]) -> Result<bool> {
        if !exists(&self.job)? {
            return Ok(false);
        }
        dir(&self.base.join("init.d"), self.uid, false)?;
        self.verify_job(&self.job, app)?;
        Ok(true)
    }
    // The verified hook itself is the preference. Never overwrite another
    // package's entry. Stage outside run-parts, then publish atomically.
    pub(super) fn set_hook(&self, app: &[u8], on: bool) -> Result<()> {
        let pending = self.root.join(PENDING_JOB);
        if exists(&pending)? {
            self.verify_job(&pending, app)?;
            disk(fs::remove_file(&pending))?;
            disk(dir(&self.root, self.uid, true)?.sync_all())?;
        }
        if self.hook(app)? == on {
            return Ok(());
        }
        let hooks = dir(&self.base.join("init.d"), self.uid, false)?;
        if on {
            self.verify(app)?;
            write_once(&pending, app, 0o700)?;
            self.verify_job(&pending, app)?;
            publish(&pending, &self.job)?;
        } else {
            disk(fs::remove_file(&self.job))?;
            disk(hooks.sync_all())?;
        }
        check(self.hook(app)? == on, "startup job changed")
    }
    pub(super) fn install(&self, pair: &Pair, original: &str) -> Result<()> {
        check(original == "TrueHD", "unsupported original model")?;
        check(
            !pair.app.is_empty() && pair.app.len() <= 4_000_000 && sha(&pair.module) == self.image,
            "incompatible package",
        )?;
        let staging = self.base.join(STAGED);
        check(!exists(&self.job)?, "remove previous startup installation")?;
        if !exists(&self.root)? {
            if !exists(&staging)? {
                mkdir(&staging)?;
                write_once(
                    &staging.join(MANIFEST),
                    self.manifest(&pair.app, original).to_string().as_bytes(),
                    0o600,
                )?;
                let bin = staging.join("bin");
                mkdir(&bin)?;
                write_once(&bin.join(APP), &pair.app, 0o700)?;
                write_once(&bin.join(driver::DRIVER), &pair.module, 0o600)?;
                disk(dir(&bin, self.uid, true)?.sync_all())?;

                disk(dir(&staging, self.uid, true)?.sync_all())?;
            }
            self.checked_unarmed(&staging, &pair.app)?;
            publish(&staging, &self.root)?;
        }
        self.checked_unarmed(&self.root, &pair.app)?;
        self.verify(&pair.app)
    }
    fn checked_unarmed(&self, p: &Path, app: &[u8]) -> Result<()> {
        self.verify_pair(p, app)?;
        empty_except(p, &["bin", PENDING_JOB, MANIFEST])?;
        empty_except(&p.join("bin"), &[APP, driver::DRIVER])?;
        check(
            !exists(&p.join(PENDING_JOB))?,
            "restore previous installation",
        )
    }
    // Caller holds the installation lock and, when the live directory
    // exists, its launch lock. The hook becomes unreachable before deletion.
    pub(super) fn remove(&self, app: &[u8]) -> Result<()> {
        let staging = self.base.join(STAGED);
        if exists(&self.root)? {
            check(!exists(&staging)?, "ambiguous deployment")?;
            self.verify_pair(&self.root, app)?;
            empty_except(&self.root.join("bin"), &[APP, driver::DRIVER])?;
            if exists(&self.root.join(syslog::CONFIG))? || exists(&self.root.join(syslog::STAGED))?
            {
                // Never claim ownership under an older receipt.
                let receipt = package::private_file(
                    &self.root.join(MANIFEST),
                    self.uid,
                    MANIFEST_LIMIT,
                    false,
                )?;
                let mut manifest = self.manifest(app, "TrueHD");
                let current = receipt == manifest.to_string().as_bytes()
                    || receipt == self.previous_manifest(app, "TrueHD").to_string().as_bytes();
                manifest = self.previous_manifest(app, "TrueHD");
                manifest["optionalDiagnostics"] = json!(["c5-launcher/syslog.conf"]);
                check(
                    current
                        || (!exists(&self.root.join(syslog::STAGED))?
                            && receipt == manifest.to_string().as_bytes()),
                    "unowned diagnostics setting",
                )?;
                empty_except(
                    &self.root,
                    &["bin", MANIFEST, syslog::CONFIG, syslog::STAGED],
                )?;
                let d = disk(Store::open(&self.root, String::new(), self.uid))?;
                disk(d.configure_syslog("off"))?;
            }
            self.set_hook(app, false)?;
            empty_except(&self.root, &["bin", MANIFEST])?;
            publish(&self.root, &staging)?;
        }
        check(!exists(&self.job)?, "unowned job")?;
        if exists(&staging)? {
            dir(&staging, self.uid, true)?;
            empty_except(&staging, &[PENDING_JOB, "bin", MANIFEST])?;
            self.verify_manifest(&staging, app)?;
            let bin = staging.join("bin");
            let job = staging.join(PENDING_JOB);
            if exists(&job)? {
                self.verify_job(&job, app)?;
            }
            if exists(&bin)? {
                dir(&bin, self.uid, true)?;
                empty_except(&bin, &[APP, driver::DRIVER])?;
                let a = bin.join(APP);
                let k = bin.join(driver::DRIVER);
                if exists(&a)? {
                    self.verify_job(&a, app)?;
                }
                if exists(&k)? {
                    self.verify_module(&k)?;
                    disk(fs::remove_file(k))?;
                }
                if exists(&a)? {
                    disk(fs::remove_file(a))?;
                }
                disk(fs::remove_dir(bin))?;
            }
            if exists(&job)? {
                disk(fs::remove_file(job))?;
            }
            disk(fs::remove_file(staging.join(MANIFEST)))?;
            disk(fs::remove_dir(staging))?;
            disk(dir(&self.base, self.uid, false)?.sync_all())?;
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::device::launcher::tests::Scratch;
    fn setup() -> (Scratch, Layout, Pair) {
        let d = Scratch::new();
        mkdir(&d.0.join("init.d")).unwrap();
        let pair = Pair {
            app: b"tested program".to_vec(),
            module: b"verified audio".to_vec(),
        };
        let layout = Layout::new(&d.0, rustix::process::geteuid().as_raw(), sha(&pair.module));
        (d, layout, pair)
    }
    #[test]
    fn owned_remote_destination_is_removed_and_legacy_files_are_protected() {
        let (_scratch, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        let d = Store::open(&l.root, "fixture".into(), l.uid).unwrap();
        d.configure_syslog("127.0.0.1:5514").unwrap();
        let receipt = l.manifest(&p.app, "TrueHD");
        let mut old = receipt.clone();
        old.as_object_mut().unwrap().remove("optionalDiagnostics");
        fs::write(l.root.join(MANIFEST), old.to_string()).unwrap();
        assert!(l.remove(&p.app).is_err());
        assert!(l.installed_exe().exists() && d.syslog_target().is_some());
        fs::write(l.root.join(MANIFEST), receipt.to_string()).unwrap();
        l.remove(&p.app).unwrap();
        assert!(!l.root.exists() && !l.job.exists());
    }
    #[test]
    fn reinstall_after_package_removal_restores_the_recorded_key_in_both_modes() {
        use std::cell::RefCell;
        for policy in [Policy::Manual, Policy::PowerOn, Policy::FirstStream] {
            let (d, l, p) = setup();
            let ui = d.0.join("package");
            mkdir(&ui).unwrap();
            fs::write(ui.join(APP), &p.app).unwrap();
            let current = RefCell::new(String::from("TrueHD"));
            l.install(&p, &current.borrow()).unwrap();
            let build = |v: &[u8]| format!("33.31.69:{}:{}", l.image, sha(v));
            let open = |v: &[u8]| Store::open(&l.root, build(v), l.uid).unwrap();
            let config = Config {
                policy,
                cycle: if policy == Policy::Manual {
                    Cycle::Once
                } else {
                    Cycle::Recurring
                },
            };
            open(&p.app)
                .lock()
                .unwrap()
                .prepare(config, || {
                    *current.borrow_mut() = profile::TRIAL.into();
                    Ok(())
                })
                .unwrap();
            let lease = open(&p.app)
                .lock()
                .unwrap()
                .claim(config, |_| Ok(()))
                .unwrap();
            fs::remove_file(ui.join(APP)).unwrap();
            fs::remove_dir(&ui).unwrap();
            // Simulate reinstalling a new UI package with the same receipt schema.
            mkdir(&ui).unwrap();
            fs::write(ui.join(APP), b"replacement UI").unwrap();
            let kept = l.installed_release().unwrap();
            let original = l.original(&kept).unwrap();
            assert_eq!(original, "TrueHD");
            assert_eq!(open(&kept).status().unwrap(), Some(("spent", config)));
            let busy =
                retire_owned(open(&kept), || panic!(), |_| panic!(), || panic!(), true).unwrap();
            assert_eq!(busy["complete"], false);
            assert_eq!(busy["retryRelease"], true);
            assert_eq!(lease.request().unwrap(), Request::Disable);
            assert!(lease.manual_disable().unwrap());
            lease.clean_exit().unwrap();
            // On readback failure there must still be both a veto and a receipt.
            assert!(retire_owned(
                open(&kept),
                || Ok(()),
                |_| Err(std::io::Error::other("readback")),
                || panic!(),
                true
            )
            .is_err());
            assert_eq!(l.original(&kept).unwrap(), original);
            assert!(l.installed_exe().exists());
            assert_eq!(open(&kept).request().unwrap(), Request::Disable);
            // A subsequent change to the managed field is not a reason
            // to skip restoring the original recorded during installation.
            *current.borrow_mut() = "changed-after-activation".into();
            let done = retire_owned(
                open(&kept),
                || Ok(()),
                |_| {
                    super::super::model::restore_key(
                        &original,
                        || Ok((current.borrow().clone(), current.borrow().clone())),
                        |request| {
                            *current.borrow_mut() = request["configs"]["tv.model.edidType"]
                                .as_str()
                                .unwrap()
                                .to_owned();
                            Ok(())
                        },
                    )
                    .map_err(std::io::Error::other)
                },
                || {
                    assert_eq!(*current.borrow(), original);
                    l.remove(&kept)
                },
                true,
            )
            .unwrap();
            assert_eq!(done["complete"], true);
            assert!(!l.present().unwrap() && !l.residual().unwrap());
            assert_eq!(fs::read(ui.join(APP)).unwrap(), b"replacement UI");
        }
    }
    #[test]
    fn return_verification_survives_exit_and_old_receipts_are_accepted() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        let mut legacy = l.previous_manifest(&p.app, "TrueHD");
        legacy["schema"] = json!("c5-dts-install-v1");
        legacy["files"]
            .as_array_mut()
            .unwrap()
            .push(json!({"path":"init.d/41-c5-dts","sha256":sha(&p.app),"mode":"0700"}));
        legacy
            .as_object_mut()
            .unwrap()
            .remove("optionalDiagnostics");
        fs::write(l.root.join(MANIFEST), legacy.to_string()).unwrap();
        assert_eq!(l.original(&p.app).unwrap(), "TrueHD");
        let list = legacy["activation"]["stateFiles"].as_array_mut().unwrap();
        assert_eq!(list.pop(), Some(json!("earc-restore")));
        fs::write(l.root.join(MANIFEST), legacy.to_string()).unwrap();
        assert_eq!(l.original(&p.app).unwrap(), "TrueHD");
        let open = || Store::open(&l.root, "fixture".into(), l.uid).unwrap();
        // Simulate losing the foreground process after the EDID was written.
        let route = b"pending route check";
        open().lock().unwrap().begin_return(route).unwrap();
        assert_eq!(open().request().unwrap(), Request::Disable);
        let lock = open().lock().unwrap();
        assert!(lock.ready().unwrap().is_none());
        assert!(lock.retire(|| Ok(())).is_err());
        assert!(lock.begin_return(b"other").is_err());
        assert!(lock.finish_return(b"other").is_err());
        drop(lock);
        assert_eq!(
            retire_owned(
                open(),
                || Ok(()),
                |_| Err(std::io::Error::other("eARC restoration pending")),
                || panic!(),
                true
            ),
            Err("eARC restoration pending")
        );
        assert!(l.installed_exe().exists());
        let done = retire_owned(
            open(),
            || Ok(()),
            |l| l.finish_return(route),
            || l.remove(&p.app),
            true,
        )
        .unwrap();
        assert_eq!(done["complete"], true);
        assert!(!l.present().unwrap() && !l.residual().unwrap());
    }

    #[test]
    fn no_activation_does_not_bypass_unverified_hdmi_or_remove_the_receipt() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        for remove in [false, true] {
            let d = Store::open(&l.root, "fixture".into(), l.uid).unwrap();
            let result = retire_owned(
                d,
                || Ok(()),
                |_| Err(std::io::Error::other("HDMI restoration pending")),
                || panic!("unverified cleanup"),
                remove,
            );
            assert_eq!(result, Err("HDMI restoration pending"));
            assert_eq!(l.original(&p.app).unwrap(), "TrueHD");
        }
        let d = Store::open(&l.root, "fixture".into(), l.uid).unwrap();
        let ok = retire_owned(d, || Ok(()), |_| Ok(()), || l.remove(&p.app), true).unwrap();
        assert_eq!(ok["hdmiProfilesVerified"], true);
        assert!(!l.present().unwrap());
    }

    #[test]
    fn uninstall_after_disable_still_verifies_saved_value() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        let d = Store::open(&l.root, "fixture".into(), l.uid).unwrap();
        let restored = std::cell::Cell::new(false);
        let result = retire_owned(
            d,
            || Ok(()),
            |_| {
                restored.set(true);
                Ok(())
            },
            || {
                assert!(restored.get());
                l.remove(&p.app)
            },
            true,
        )
        .unwrap();
        assert_eq!(result["complete"], true);
    }
    #[test]
    fn receipt_changes_never_direct_deletion_or_override_the_allowed_original() {
        let (d, l, p) = setup();
        let outside = d.0.join("unrelated");
        fs::write(&outside, b"keep").unwrap();
        assert!(l.install(&p, "TrueHD+dts").is_err());
        l.install(&p, "TrueHD").unwrap();
        for (from, to) in [
            ("c5-launcher/bin/c5-supervisor", "../unrelated"),
            ("TrueHD", "other"),
            ("0700", "0777"),
        ] {
            let altered = l.manifest(&p.app, "TrueHD").to_string().replace(from, to);
            fs::write(l.root.join(MANIFEST), altered).unwrap();
            assert!(l.installed_release().is_err());
            assert!(l.remove(&p.app).is_err());
            assert!(l.installed_exe().exists());
            assert_eq!(fs::read(&outside).unwrap(), b"keep");
        }
    }
    #[test]
    fn quiet_install_is_idempotent_and_removal_requires_retirement() {
        let (d, l, p) = setup();
        let _lock = l.lock().unwrap();
        assert!(l.lock().is_err());
        l.install(&p, "TrueHD").unwrap();
        let inode = l.installed_exe().metadata().unwrap().ino();
        l.install(&p, "TrueHD").unwrap();
        assert_eq!(inode, l.installed_exe().metadata().unwrap().ino());
        empty_except(&l.root, &["bin", MANIFEST]).unwrap();
        let blocked = l.root.join("spent");
        fs::write(&blocked, "unknown").unwrap();
        assert!(l.remove(&p.app).is_err());
        assert!(l.installed_exe().exists());
        fs::remove_file(blocked).unwrap();
        l.remove(&p.app).unwrap();
        l.remove(&p.app).unwrap();
        empty_except(&d.0, &["init.d"]).unwrap();
        empty_except(&d.0.join("init.d"), &[]).unwrap();
    }
    #[test]
    fn manual_install_never_creates_an_autostart_entry() {
        let (d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        assert!(!l.job.exists());
        assert_eq!(
            l.manifest(&p.app, "TrueHD")["optionalStartup"]["path"],
            "init.d/41-c5-dts"
        );
        fs::rename(&l.root, d.0.join(STAGED)).unwrap();
        l.install(&p, "TrueHD").unwrap();
        empty_except(&d.0.join("init.d"), &[]).unwrap();
        l.remove(&p.app).unwrap();
        assert!(!l.root.exists());
    }
    #[test]
    fn startup_is_opt_in_reversible_and_removed_with_syslog() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        for on in [true, true, false, false, true] {
            l.set_hook(&p.app, on).unwrap();
            assert_eq!(l.hook(&p.app), Ok(on));
            l.verify(&p.app).unwrap();
        }
        Store::open(&l.root, "fixture".into(), l.uid)
            .unwrap()
            .configure_syslog("127.0.0.1:5514")
            .unwrap();
        l.remove(&p.app).unwrap();
        assert!(!l.job.exists() && !l.root.exists());
    }
    #[test]
    fn previous_manual_receipt_with_forwarding_is_removable() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        fs::write(
            l.root.join(MANIFEST),
            l.previous_manifest(&p.app, "TrueHD").to_string(),
        )
        .unwrap();
        Store::open(&l.root, "fixture".into(), l.uid)
            .unwrap()
            .configure_syslog("127.0.0.1:5514")
            .unwrap();
        assert!(l.set_hook(&p.app, true).is_err());
        assert_eq!(l.original(&p.app).unwrap(), "TrueHD");
        l.remove(&p.app).unwrap();
        assert!(!l.root.exists());
    }
    #[test]
    fn never_replace_or_remove_an_unknown_hook() {
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        write_once(&l.job, b"foreign", 0o700).unwrap();
        assert!(l.set_hook(&p.app, true).is_err());
        assert!(l.set_hook(&p.app, false).is_err());
        assert_eq!(fs::read(&l.job).unwrap(), b"foreign");
    }
    #[test]
    fn changed_permissions_block_deletion_until_verified() {
        use std::os::unix::fs::PermissionsExt;
        let (_d, l, p) = setup();
        l.install(&p, "TrueHD").unwrap();
        for (path, mode) in [
            (l.installed_exe(), 0o700),
            (l.root.join("bin").join(driver::DRIVER), 0o600),
        ] {
            fs::set_permissions(&path, fs::Permissions::from_mode(mode & !0o200)).unwrap();
            assert!(l.verify(&p.app).is_err() && l.remove(&p.app).is_err());
            assert!(l.installed_exe().exists() && path.exists());
            fs::set_permissions(&path, fs::Permissions::from_mode(mode)).unwrap();
        }
        l.remove(&p.app).unwrap();
    }
    #[test]
    fn refuse_foreign_entry_redirected_directory_or_modified_pair() {
        let (d, l, p) = setup();
        fs::write(&l.job, "foreign").unwrap();
        assert!(l.install(&p, "TrueHD").is_err() && l.remove(&p.app).is_err());
        assert_eq!(fs::read_to_string(&l.job).unwrap(), "foreign");
        fs::remove_file(&l.job).unwrap();
        std::os::unix::fs::symlink(d.0.join("init.d"), &l.root).unwrap();
        assert!(l.install(&p, "TrueHD").is_err());
        fs::remove_file(&l.root).unwrap();
        l.install(&p, "TrueHD").unwrap();
        fs::write(l.root.join("bin").join(driver::DRIVER), "changed").unwrap();
        assert!(l.remove(&p.app).is_err() && l.verify(&p.app).is_err());
        assert!(l.installed_exe().exists());
    }
}
