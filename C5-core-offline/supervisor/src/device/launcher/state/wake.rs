//! A notification only shortens the idle wait. Only the validated
//! on-disk stop request and existing owner can authorize release.
use super::*;
use rustix::event::{poll, PollFd, PollFlags, Timespec};
use rustix::fd::OwnedFd;
use rustix::fs::inotify::*;

struct Notice(OwnedFd, i32);

impl Notice {
    fn new(store: &Store) -> io::Result<Self> {
        store.check_dir()?;
        let fd = init(CreateFlags::NONBLOCK | CreateFlags::CLOEXEC)?;
        let wd = add_watch(&fd, &store.path, WatchFlags::CLOSE_WRITE)?;
        store.check_dir()?;
        Ok(Self(fd, wd))
    }

    fn stop_written(&self, duration: Duration) -> io::Result<bool> {
        let mut fds = [PollFd::new(&self.0, PollFlags::IN)];
        let timeout = Timespec::try_from(duration).map_err(io::Error::other)?;
        if poll(&mut fds, Some(&timeout))? == 0 {
            return Ok(false);
        }
        require(fds[0].revents() == PollFlags::IN)?;
        let mut buf = [std::mem::MaybeUninit::uninit(); 1024];
        let mut reader = Reader::new(&self.0, &mut buf);
        for _ in 0..32 {
            match reader.next() {
                Ok(event) => {
                    require(
                        event.wd() == self.1 && event.events().contains(ReadFlags::CLOSE_WRITE),
                    )?;
                    if event.file_name().is_some_and(|s| {
                        s.to_bytes() == OFF.as_bytes() || s.to_bytes() == STOP.as_bytes()
                    }) {
                        return Ok(true);
                    }
                }
                Err(rustix::io::Errno::WOULDBLOCK) => return Ok(false),
                Err(_) => return Err(io::Error::other("stop observation unavailable")),
            }
        }
        Ok(false)
    }
}

impl Lease {
    pub(in crate::device::launcher) fn waiter(&self) -> impl FnMut(Duration) + '_ {
        let mut watch = Notice::new(&self.locked.0).ok();
        move |period| {
            let start = Instant::now();
            // A settings file can be closed during the same wait. Continue
            // listening within the original budget, and bound queue draining.
            for _ in 0..8 {
                let Some(w) = &watch else { break };
                let left = period.saturating_sub(start.elapsed());
                if left.is_zero() {
                    break;
                }
                match w.stop_written(left) {
                    Ok(true) if matches!(self.request(), Ok(Request::Disable | Request::Stop)) => {
                        return;
                    }
                    Err(_) => watch = None,
                    _ => {}
                }
            }
            // Lost, unsupported, unrelated or invalid events preserve the
            // normal polling interval and never authorize extra HDMI work.
            std::thread::sleep(period.saturating_sub(start.elapsed()));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::device::launcher::tests::{config, Scratch};
    use std::thread;

    #[test]
    fn worker_uses_real_marker_and_exclusive_handoff() {
        let s = Scratch::new();
        s.arm(config());
        let lease = s.lock().claim(config(), |_| Ok(())).unwrap();
        assert!(s.open().busy().unwrap());
        assert!(s.open().lock().is_err());
        let start = Instant::now();
        thread::scope(|scope| {
            let mut wait = lease.waiter();
            // Make unrelated traffic readable before the true notification.
            std::fs::write(s.0.join("other"), b"app-disable\n").unwrap();
            let receipt = s.open();
            let request = scope.spawn(move || {
                thread::sleep(Duration::from_millis(8));
                receipt.disable_from_app().unwrap();
                receipt
                    .lock_for_release(Duration::from_millis(750))
                    .unwrap()
            });
            wait(Duration::from_secs(2));
            assert!(lease.manual_disable().unwrap());
            assert!(s.open().busy().unwrap());
            drop(wait);
            lease.clean_exit().unwrap();
            let guard = request.join().unwrap();
            assert!(s.open().busy().unwrap());
            assert_eq!(guard.request().unwrap(), Request::Disable);
            guard.retire(|| Ok(())).unwrap();
        });
        assert_eq!(s.open().request().unwrap(), Request::Run);
        eprintln!("handoff incl. 8ms sender delay: {:?}", start.elapsed());
    }

    #[test]
    fn already_queued_request_wakes_without_the_next_poll() {
        let s = Scratch::new();
        s.arm(config());
        let lease = s.lock().claim(config(), |_| Ok(())).unwrap();
        let mut wait = lease.waiter();
        let start = Instant::now();
        s.open().disable_from_app().unwrap();
        wait(Duration::from_secs(2));
        assert!(lease.manual_disable().unwrap());
        assert!(start.elapsed() < Duration::from_secs(1));
        drop(wait);
        lease.clean_exit().unwrap();
    }

    #[test]
    fn unrelated_notification_does_not_create_a_new_poll_or_release() {
        let s = Scratch::new();
        s.arm(config());
        let lease = s.lock().claim(config(), |_| Ok(())).unwrap();
        let mut wait = lease.waiter();
        std::fs::write(s.0.join("extra"), b"app-disable\n").unwrap();
        let start = Instant::now();
        wait(Duration::from_millis(30));
        assert!(start.elapsed() >= Duration::from_millis(30));
        assert_eq!(lease.request().unwrap(), Request::Run);
        s.open().signal(Request::Stop).unwrap();
        wait(Duration::from_secs(2));
        assert!(!lease.manual_disable().unwrap());
        assert_eq!(lease.request().unwrap(), Request::Stop);
    }

    #[test]
    fn contended_timeout_preserves_the_veto_without_taking_ownership() {
        let s = Scratch::new();
        s.arm(config());
        let lease = s.lock().claim(config(), |_| Ok(())).unwrap();
        s.open().disable_from_app().unwrap();
        assert!(
            matches!(s.open().lock_for_release(Duration::from_millis(8)),
            Err(e) if e.kind() == io::ErrorKind::WouldBlock)
        );
        assert!(lease.manual_disable().unwrap());
        assert!(s.open().busy().unwrap());
        lease.clean_exit().unwrap();
        assert_eq!(s.lock().request().unwrap(), Request::Disable);
    }
}
