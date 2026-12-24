//! Optional RFC 5424 local0 diagnostics. No DNS, connection, acknowledgement,
//! retry, queue or local spool. No return value from logging reaches policy.
use super::trace::Event;
use std::io;
use std::net::{Ipv4Addr, SocketAddrV4, UdpSocket};
#[cfg(not(test))]
use std::path::Path;

pub(super) const CONFIG: &str = "syslog.conf";

pub(super) fn endpoint(raw: &[u8]) -> Option<SocketAddrV4> {
    let s = std::str::from_utf8(raw).ok()?;
    let s = s.strip_suffix('\n').unwrap_or(s);
    let addr = s.parse::<SocketAddrV4>().ok()?;
    let ip = addr.ip();
    // Restrict the optional plaintext transport to a numeric local endpoint.
    ((ip.is_private() || ip.is_loopback()) && addr.port() != 0 && addr.to_string() == s)
        .then_some(addr)
}

fn packet(ev: Event, at: u64) -> Option<String> {
    let severity = match ev {
        Event::Refused
        | Event::OwnerFailed
        | Event::ReleaseFailed
        | Event::AckFailed
        | Event::RearmFailed
        | Event::BootUnconfirmed
        | Event::HealthFailed
        | Event::StandbyRead
        | Event::ProfileUnconfirmed => 4,
        _ => 6,
    };
    let name = serde_json::to_value(ev).ok()?;
    let name = name.as_str()?;
    // NILVALUE timestamp/hostname. The receiver timestamps packets.
    // No raw errors, titles, addresses, identifiers or device payloads.
    Some(format!(
        "<{}>1 - - c5-dts {} {} - uptime_ms={at}",
        128 + severity,
        std::process::id(),
        name
    ))
}

fn udp(target: SocketAddrV4, data: &[u8]) -> io::Result<usize> {
    let socket = UdpSocket::bind((Ipv4Addr::UNSPECIFIED, 0))?;
    socket.set_nonblocking(true)?;
    socket.send_to(data, target)
}

fn deliver(
    ev: Event,
    target: SocketAddrV4,
    send: impl FnOnce(SocketAddrV4, &[u8]) -> io::Result<usize>,
) {
    if let Some(msg) = packet(ev, super::now() / 1000) {
        let _ = send(target, msg.as_bytes());
    }
}
#[cfg(not(test))]
pub(super) fn log(ev: Event) {
    let path = Path::new(super::app::BASE).join("c5-launcher");
    let Some(d) = super::Store::open(&path, String::new(), 0).ok() else {
        return;
    };
    let Some(target) = d.syslog_target() else {
        return;
    };
    deliver(ev, target, udp);
}

// Offline simulator injection only. Unit tests never look up the installed
// endpoint and never send packets except to their own loopback collector.
#[cfg(test)]
thread_local! {
    static SINK: std::cell::Cell<Option<(SocketAddrV4,Sender)>> = const {std::cell::Cell::new(None)};
}
#[cfg(test)]
type Sender = fn(SocketAddrV4, &[u8]) -> io::Result<usize>;
#[cfg(test)]
pub(super) fn simulate(target: SocketAddrV4, sender: Option<Sender>, run: impl FnOnce()) {
    assert!(target.ip().is_loopback());
    SINK.set(Some((target, sender.unwrap_or(udp))));
    run();
    SINK.set(None);
}
#[cfg(test)]
pub(super) fn log(ev: Event) {
    if let Some((target, send)) = SINK.get() {
        deliver(ev, target, send);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::net::SocketAddr;
    #[test]
    fn local_numeric_destination_only() {
        for s in [
            "",
            "remote:514",
            "8.8.8.8:514",
            "192.168.0.1:0",
            "239.1.2.3:514",
            "192.168.0.1:12345\nspoof",
            "127.0.0.1:65536",
            "0.0.0.0:123",
        ] {
            assert!(endpoint(s.as_bytes()).is_none());
        }
        assert_eq!(endpoint(b"192.168.10.2:5514\n").unwrap().port(), 5514);
    }
    #[test]
    fn collector_can_disappear_and_resume_without_a_backlog() {
        let listen = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let SocketAddr::V4(dest) = listen.local_addr().unwrap() else {
            panic!()
        };
        let receive = |s: &UdpSocket| {
            s.set_read_timeout(Some(std::time::Duration::from_secs(1)))
                .unwrap();
            let mut buf = [0; 256];
            let n = s.recv(&mut buf).unwrap();
            String::from_utf8(buf[..n].to_vec()).unwrap()
        };
        deliver(Event::Verified, dest, udp);
        let line = receive(&listen);
        assert!(line.starts_with("<134>1 - - c5-dts "));
        assert!(line.contains(" verified - uptime_ms="));
        drop(listen);
        for _ in 0..32 {
            deliver(Event::StandbyClock, dest, udp);
        }
        let listen = UdpSocket::bind(dest).unwrap();
        deliver(Event::BootUnconfirmed, dest, udp);
        let line = receive(&listen);
        assert!(line.starts_with("<132>1 - - c5-dts "));
        assert!(line.contains(" boot_unconfirmed - uptime_ms="));
        assert!(!line.contains("127.0.0.1"));
        for kind in [
            io::ErrorKind::WouldBlock,
            io::ErrorKind::ConnectionRefused,
            io::ErrorKind::NetworkUnreachable,
            io::ErrorKind::PermissionDenied,
        ] {
            let mut attempts = 0;
            deliver(Event::Standby, dest, |_, _| {
                attempts += 1;
                Err(kind.into())
            });
            assert_eq!(attempts, 1);
        }
    }
}
