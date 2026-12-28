//! Optional RFC 5424 local0 diagnostics. No DNS, connection, acknowledgement,
//! retry, queue or local spool. No return value from logging reaches policy.
use super::trace::Event;
use std::io;
use std::net::{Ipv4Addr, SocketAddrV4, UdpSocket};
#[cfg(not(test))]
use std::path::Path;

pub(super) const STAGED: &str = "syslog.pending";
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

// Only an explicit foreground test reports local send errors to the UI.
pub(super) fn test_message(dest: SocketAddrV4) -> io::Result<()> {
    let packet = verbose_packet("syslog_test", "action=manual", super::now())
        .ok_or(io::Error::other("invalid test message"))?;
    let n = udp(dest, packet.as_bytes())?;
    if n != packet.len() {
        return Err(io::Error::other("incomplete send"));
    }
    Ok(())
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
fn target() -> Option<SocketAddrV4> {
    let path = Path::new(super::app::BASE).join("c5-launcher");
    super::Store::open(&path, String::new(), 0)
        .ok()?
        .syslog_target()
}
#[cfg(not(test))]
pub(super) fn log(ev: Event) {
    if let Some(dest) = target() {
        deliver(ev, dest, udp);
    }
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

// Detailed diagnostics are separate from the bounded on-TV event list.
// Only call with fixed keys, enum tags, static errors and selected audio
// fields. Never forward a raw service response, path, ticket or EDID.
use std::{
    cell::RefCell,
    collections::BTreeMap,
    fmt,
    sync::atomic::{AtomicU32, Ordering},
};
static SEQUENCE: AtomicU32 = AtomicU32::new(0);
#[derive(Default)]
struct Changes(BTreeMap<&'static str, (u64, String)>);
impl Changes {
    fn due(&mut self, topic: &'static str, body: &str, at: u64) -> bool {
        if let Some((last, prior)) = self.0.get(topic) {
            let elapsed = at.saturating_sub(*last);
            if elapsed < 100_000 || (prior == body && elapsed < 30_000_000) {
                return false;
            }
        }
        self.0.insert(topic, (at, body.to_owned()));
        true
    }
}
thread_local! {
 static SENT:RefCell<Changes>=RefCell::new(Changes::default());
}
fn verbose_packet(topic: &'static str, body: &str, at: u64) -> Option<String> {
    let tag = |c: u8| c.is_ascii_lowercase() || c == b'_' || c.is_ascii_digit();
    if topic.is_empty()
        || topic.len() > 32
        || !topic.bytes().all(tag)
        || body.is_empty()
        || body.len() > 960
        || !body.split(' ').all(|field| {
            field.split_once('=').is_some_and(|(k, v)| {
                !k.is_empty()
                    && k.len() <= 32
                    && k.bytes().all(tag)
                    && !v.is_empty()
                    && v.len() <= 152
                    && v.bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"._,:+-".contains(&b))
            })
        })
    {
        return None;
    }
    let level = if topic.ends_with("_failed") { 132 } else { 134 };
    let seq = SEQUENCE.fetch_add(1, Ordering::Relaxed);
    Some(format!(
        "<{level}>1 - - c5-dts {} {topic} - uptime_ms={} ver=0.1.29 seq={seq} {body}",
        std::process::id(),
        at / 1000
    ))
}
pub(in crate::device) fn detail(topic: &'static str, args: fmt::Arguments<'_>) {
    let at = super::now();
    let body = args.to_string();
    if !SENT
        .try_with(|d| {
            d.try_borrow_mut()
                .is_ok_and(|mut s| s.due(topic, &body, at))
        })
        .unwrap_or(false)
    {
        return;
    }
    #[cfg(not(test))]
    let dest = target();
    #[cfg(test)]
    let dest = SINK.with(|s| s.get().map(|p| p.0));
    let Some(dest) = dest else { return };
    if let Some(line) = verbose_packet(topic, &body, at) {
        #[cfg(not(test))]
        let _ = udp(dest, line.as_bytes());
        #[cfg(test)]
        SINK.with(|s| {
            if let Some((_, send)) = s.get() {
                let _ = send(dest, line.as_bytes());
            }
        });
    }
}
pub(in crate::device) fn reason_text(why: &str) -> String {
    why.chars()
        .take(104)
        .map(|c| {
            if c.is_ascii_alphanumeric() {
                c.to_ascii_lowercase()
            } else {
                '_'
            }
        })
        .collect()
}
pub(in crate::device) fn reason(phase: &'static str, why: &'static str) {
    let text = reason_text(why);
    detail(phase, format_args!("reason={text}"));
}
fn atom(s: &str) -> &str {
    if !s.is_empty()
        && s.len() <= 32
        && s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._+-".contains(&b))
    {
        s
    } else {
        "unknown"
    }
}
fn row(s: &[String]) -> String {
    s.iter().map(|v| atom(v)).collect::<Vec<_>>().join(",")
}
pub(in crate::device) fn input(h: &[String; 6]) {
    detail(
        "hdmi",
        format_args!(
            "connected={} audio={} codec={} rate={} n={} cts={}",
            atom(&h[0]),
            atom(&h[1]),
            atom(&h[2]),
            atom(&h[3]),
            atom(&h[4]),
            atom(&h[5])
        ),
    );
}
pub(in crate::device) fn frame(f: &crate::device::audio::Frame) {
    let slot = |i: usize| {
        f.decoders
            .get(i)
            .map_or_else(|| "missing".to_string(), |d| row(d))
    };
    detail("audio",format_args!("driver={} codec={} rate={} slots={} dec0={} dec1={} arc={} arc_on={} earc={} optical={} arc_uf={} optical_uf={} optical_mode={} mix={}",
 u8::from(f.owner!=0),atom(&f.hdmi[2]),atom(&f.hdmi[3]),f.decoders.len(),slot(0),slot(1),row(&f.outputs.2),atom(&f.arc_on),row(&f.outputs.3),row(&f.outputs.1),
 atom(f.arc_fields["Underflow"].as_str().unwrap_or("")),atom(f.optic_fields["underflow"].as_str().unwrap_or("")),atom(f.optic_fields["mode"].as_str().unwrap_or("")),atom(f.optic_fields["mix"].as_str().unwrap_or(""))));
}
pub(in crate::device) fn counters(stats: &crate::Stats) {
    // Static allowlist from audio::counters. No other sysfs content.
    let pairs: Vec<_> = stats.iter().map(|(k, v)| format!("{k}={v}")).collect();
    detail("driver_stats", format_args!("{}", pairs.join(" ")));
}
#[cfg(test)]
mod detail_tests {
    use super::*;
    #[test]
    fn details_are_bounded_and_single_line() {
        let v = verbose_packet("shutdown_failed", "reason=not_quiet delta_ms=22", 31230).unwrap();
        assert!(
            v.starts_with("<132>1 - - c5-dts ")
                && v.contains("shutdown_failed - uptime_ms=31 ver=0.1.29 seq=")
        );
        for s in [
            "",
            "a",
            "=oops",
            "bad=",
            "a=3\nb=2",
            "name=path/to/key",
            "a=1 b=2=c",
            "a=α",
        ] {
            assert!(verbose_packet("data", s, 0).is_none());
        }
        assert!(verbose_packet("bad topic", "a=b", 0).is_none());
        assert!(verbose_packet("data", &format!("a={}", "1".repeat(1024)), 0).is_none());
        assert_eq!(atom("a message"), "unknown");
    }
    #[test]
    fn transitions_periodic_snapshots_and_burst_limits() {
        let mut d = Changes::default();
        assert!(d.due("audio", "codec=PCM", 0));
        assert!(!d.due("audio", "codec=DTS", 99_999));
        assert!(d.due("audio", "codec=DTS", 100_000));
        assert!(d.due("hdmi", "codec=DTS", 100_000));
        assert!(!d.due("audio", "codec=DTS", 30_099_999));
        assert!(d.due("audio", "codec=DTS", 30_100_000));
    }
    #[test]
    fn detailed_udp_and_failure_are_isolated() {
        let sock = UdpSocket::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        sock.set_read_timeout(Some(std::time::Duration::from_secs(1)))
            .unwrap();
        let std::net::SocketAddr::V4(dest) = sock.local_addr().unwrap() else {
            panic!()
        };
        simulate(dest, None, || {
            input(&["1", "1", "DTS_HD", "192000", "2048", "600"].map(str::to_owned))
        });
        let mut buf = [0u8; 1200];
        let n = sock.recv(&mut buf).unwrap();
        assert!(std::str::from_utf8(&buf[..n])
            .unwrap()
            .contains("codec=DTS_HD rate=192000 n=2048 cts=600"));
        simulate(
            dest,
            Some(|_, _| Err(io::ErrorKind::WouldBlock.into())),
            || reason("owner_failed", "lost launcher ownership"),
        );
    }
}
