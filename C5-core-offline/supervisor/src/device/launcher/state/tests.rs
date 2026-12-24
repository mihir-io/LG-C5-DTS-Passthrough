use super::*;
use crate::device::launcher::tests::{config, Scratch};
use std::os::unix::fs::{symlink, PermissionsExt};

#[test]
fn syslog_settings_have_no_launch_authority() {
    let s = Scratch::new();
    let c = config();
    let d = s.open();
    let file = s.0.join("syslog.conf");
    assert!(d.syslog_target().is_none());
    assert!(d.configure_syslog("example.invalid:514").is_err());
    d.configure_syslog("127.0.0.1:5514").unwrap();
    assert_eq!(d.syslog_target().unwrap().port(), 5514);
    assert!(s.lock().ready().unwrap().is_none());
    s.arm(c);
    let before = std::fs::read(s.0.join(ARMED)).unwrap();
    std::fs::write(&file, b"broken").unwrap();
    assert!(d.syslog_target().is_none());
    assert_eq!(s.lock().ready().unwrap(), Some(c));
    d.configure_syslog("off").unwrap();
    symlink(s.0.join(ARMED), &file).unwrap();
    assert!(d.syslog_target().is_none());
    assert!(d.configure_syslog("off").is_err());
    assert!(d.configure_syslog("10.0.0.1:5514").is_err());
    assert_eq!(std::fs::read(s.0.join(ARMED)).unwrap(), before);
    drop(s.lock().claim(c, |_| Ok(())).unwrap());
    assert!(s.lock().unconfirmed());
    assert!(s.lock().ready().unwrap().is_none());
}

#[test]
fn absent_corrupt_and_mismatched_records_stay_off() {
    let s = Scratch::new();
    assert_eq!(s.lock().ready().unwrap(), None);
    let c = config();
    s.arm(c);
    let dir = s.open();
    let stale = Store::open(&s.0, "stale".into(), dir.uid).unwrap();
    assert!(stale.lock().unwrap().ready().is_err());
    assert!(Store::open(&s.0, "build".into(), dir.uid + 1).is_err());
    for data in [b"".as_slice(), b"c5-v1", b"power-on once", &[1; 513]] {
        std::fs::write(s.0.join(ARMED), data).unwrap();
        assert!(s.lock().ready().is_err());
    }
    let s = Scratch::new();
    s.arm(c);
    s.open().create(SPENT, &s.open().bytes(c)).unwrap();
    assert!(s.lock().ready().is_err());
    assert!(s.lock().claim(c, |_| Ok(())).is_err());
}
#[test]
fn links_wrong_permissions_and_replaced_directory_are_rejected() {
    let c = config();
    for hard in [true, false] {
        let s = Scratch::new();
        s.open().create("other", &s.open().bytes(c)).unwrap();
        let src = s.0.join("other");
        let dst = s.0.join(ARMED);
        if hard {
            std::fs::hard_link(src, dst).unwrap()
        } else {
            symlink(src, dst).unwrap()
        }
        assert!(s.lock().ready().is_err());
    }
    let s = Scratch::new();
    s.arm(c);
    let l = s.lock();
    std::fs::set_permissions(s.0.join(ARMED), std::fs::Permissions::from_mode(0o644)).unwrap();
    assert!(l.ready().is_err());
    std::fs::set_permissions(&s.0, std::fs::Permissions::from_mode(0o755)).unwrap();
    assert!(l.ready().is_err());
    let a = Scratch::new();
    let b = Scratch::new();
    a.arm(c);
    let lock = a.lock();
    std::fs::rename(&a.0, b.0.join("moved")).unwrap();
    std::fs::create_dir(&a.0).unwrap();
    assert!(lock.claim(c, |_| Ok(())).is_err());
}
#[test]
fn interrupted_setup_retains_receipt_but_cannot_load() {
    let s = Scratch::new();
    let l = s.lock();
    assert!(l
        .prepare(config(), || Err(io::Error::other("model readback")))
        .is_err());
    assert!(s
        .open()
        .status()
        .unwrap()
        .is_some_and(|(key, _)| key == PENDING));
    assert_eq!(l.ready().unwrap(), None);
    assert!(l.retire(|| panic!("not disabled")).is_err());
    s.open().signal(Request::Disable).unwrap();
    assert!(l
        .retire(|| Err(io::Error::other("model not restored")))
        .is_err());
    assert_eq!(l.request().unwrap(), Request::Disable);
    l.retire(|| Ok(())).unwrap();
    assert_eq!(s.open().status().unwrap(), None);
    assert_eq!(l.request().unwrap(), Request::Run);
}
#[test]
fn cuts_before_and_after_directory_sync_never_grant_two_attempts() {
    use Boundary::*;
    for phase in [BeforeRename, Renamed, Synced, Verified] {
        let s = Scratch::new();
        let c = config();
        s.arm(c);
        let attempt = s.lock().claim(c, |at| {
            if at == phase {
                Err(io::Error::other("interruption"))
            } else {
                Ok(())
            }
        });
        assert!(attempt.is_err());
        assert_eq!(s.lock().ready().unwrap().is_some(), phase == BeforeRename);
        if phase == BeforeRename {
            drop(s.lock().claim(c, |_| Ok(())).unwrap())
        }
        assert_eq!(s.lock().ready().unwrap(), None);
    }
}
#[test]
fn no_overwriting_a_veto_or_competing_spent_file() {
    let c = config();
    for key in [OFF, STOP, SPENT] {
        let s = Scratch::new();
        s.arm(c);
        assert!(s
            .lock()
            .claim(c, |at| {
                if at == Boundary::BeforeRename {
                    s.open().create(key, b"hold")?
                }
                Ok(())
            })
            .is_err());
        assert_eq!(std::fs::read(s.0.join(key)).unwrap(), b"hold");
    }
}
#[test]
fn a_duplicated_descriptor_cannot_extend_a_completed_transaction() {
    let s = Scratch::new();
    let held = s.lock();
    let child_copy = held.0.dir.try_clone().unwrap();
    assert!(s.open().lock().is_err());
    drop(held);
    let next = s.lock();
    drop(child_copy);
    assert!(s.open().lock().is_err());
    drop(next);
}
#[test]
fn restart_only_restores_owned_inactive_state() {
    let s = Scratch::new();
    assert!(!s.lock().reconcile(|| panic!("unowned")).unwrap());
    s.arm(config());
    assert!(!s.lock().reconcile(|| panic!("still enabled")).unwrap());
    drop(s.lock().claim(config(), |_| Ok(())).unwrap());
    assert!(s
        .lock()
        .reconcile(|| Err(io::Error::other("busy")))
        .is_err());
    assert!(s.lock().reconcile(|| Ok(())).unwrap());
    assert_eq!(s.open().status().unwrap(), Some((SPENT, config())));
    assert!(s.lock().ready().unwrap().is_none());
    let s = Scratch::new();
    s.arm(config());
    s.open().signal(Request::Disable).unwrap();
    assert!(s.lock().reconcile(|| Ok(())).unwrap());
    std::fs::write(s.0.join(ARMED), b"wrong").unwrap();
    assert!(s.lock().reconcile(|| panic!("corrupt")).is_err());
}
#[test]
fn lock_and_consumption_have_one_winner() {
    let s = Scratch::new();
    let c = config();
    s.arm(c);
    let barrier = std::sync::Barrier::new(16);
    let count = std::thread::scope(|scope| {
        let group: Vec<_> = (0..16)
            .map(|_| {
                scope.spawn(|| {
                    let d = s.open();
                    barrier.wait();
                    d.lock().and_then(|l| l.claim(c, |_| Ok(()))).is_ok()
                })
            })
            .collect();
        group
            .into_iter()
            .filter_map(|h| h.join().unwrap().then_some(()))
            .count()
    });
    assert_eq!(count, 1);
    assert_eq!(s.lock().ready().unwrap(), None);
}
#[test]
fn only_clean_shutdown_can_rearm_recurring() {
    let c = config();
    let s = Scratch::new();
    s.arm(c);
    let lease = s.lock().claim(c, |_| Ok(())).unwrap();
    assert!(s.open().lock().is_err());
    assert!(lease.clean_exit().is_err());
    assert_eq!(s.lock().ready().unwrap(), None);
    let s = Scratch::new();
    s.arm(c);
    let lease = s.lock().claim(c, |_| Ok(())).unwrap();
    s.open().signal(Request::Stop).unwrap();
    s.open().signal(Request::Disable).unwrap();
    lease.clean_exit().unwrap();
    assert_eq!(s.lock().ready().unwrap(), None);
    assert_eq!(s.open().request().unwrap(), Request::Disable);
}
