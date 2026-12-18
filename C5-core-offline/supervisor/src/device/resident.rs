//! Classify changes first. No audio mixer is written. A user's later source
//! or output choice always takes precedence over automatic reconnection.
use super::live::Engine;
mod outputs;
use super::*;
pub(super) use outputs::exercise;
use std::sync::mpsc::{Receiver, TryRecvError};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Away {
    Active,
    Receiver,
    Earc,
    Auto,
    Optical,
    Speaker,
    Bluetooth,
    InputPcm,
    OutputPcm,
    Game,
    Deep,
    Other,
}
impl Away {
    fn name(self) -> &'static str {
        match self {
            Self::Active => "active",
            Self::Receiver => "orei",
            Self::Earc => "earc",
            Self::Auto => "auto",
            Self::Optical => "optical",
            Self::Speaker => "speaker",
            Self::Bluetooth => "buds",
            Self::InputPcm => "inpcm",
            Self::OutputPcm => "pcm",
            Self::Game => "game",
            Self::Deep => "deep",
            Self::Other => "other",
        }
    }
}
#[derive(Debug, Clone)]
struct Route {
    port: String,
    pins: [u8; 2],
    menu: [String; 5],
    display: [String; 2],
    issued: u64,
    at: u64,
}
impl Route {
    fn read() -> Result<Self> {
        let issued = now();
        let port = foreground()?;
        let pins = pins()?;
        let menu = menu()?;
        let display = if port == "3" {
            display()?
        } else {
            ["on".into(), "4k".into()]
        };
        let at = now();
        check(at - issued < 2_400_000, "stale LG settings")?;
        Ok(Self {
            port,
            pins,
            menu,
            display,
            issued,
            at,
        })
    }
    fn away(&self) -> Option<Away> {
        if self.pins[1] == 0 {
            return Some(Away::Receiver);
        }
        if self.pins[0] == 0 && self.port != "1" {
            return Some(Away::Active);
        }
        if !matches!(self.port.as_str(), "1" | "3") {
            return Some(Away::Other);
        }
        let m = &self.menu;
        match (
            m[0].as_str(),
            m[1].as_str(),
            m[2].as_str(),
            m[if self.port == "3" { 3 } else { 4 }].as_str(),
        ) {
            ("external_arc", "passThrough", "on", "bitstream") => {
                match (self.display[0].as_str(), self.display[1].as_str()) {
                    ("on", "4k") => None,
                    ("off", "4k") => Some(Away::Game),
                    ("on", "off") => Some(Away::Deep),
                    _ => Some(Away::Other),
                }
            }
            ("external_arc", "passThrough", "off", "bitstream") => Some(Away::Earc),
            ("external_arc", "auto", "on", "bitstream") => Some(Away::Auto),
            ("external_arc", "pcm", "on", "bitstream") => Some(Away::OutputPcm),
            ("external_arc", "passThrough", "on", "pcm") => Some(Away::InputPcm),
            ("tv_speaker", "passThrough", "on", "bitstream") => Some(Away::Speaker),
            ("external_optical", "passThrough", "on", "bitstream") => Some(Away::Optical),
            ("bt_audio" | "bt_soundbar", "passThrough", "on", "bitstream") => Some(Away::Bluetooth),
            _ => Some(Away::Other),
        }
    }
}
#[derive(Debug)]
struct Gap {
    kind: Away,
    since: u64,
    count: u64,
    automatic: bool,
    cancelled: bool,
    issued: bool,
    up: Option<u64>,
    job: Option<u64>,
    next: u64,
    returned: Option<u64>,
    off: bool,
    reduced: bool,
    armed: bool,
    first: Option<u64>,
    on: bool,
}
impl Gap {
    fn new(kind: Away, since: u64, count: u64) -> Self {
        Self {
            kind,
            since,
            count,
            automatic: false,
            cancelled: false,
            issued: false,
            up: None,
            job: None,
            next: 0,
            returned: None,
            off: false,
            reduced: false,
            armed: false,
            first: None,
            on: false,
        }
    }
    fn detour(&mut self, r: &Route) {
        match self.kind {
            Away::Active => {
                if r.port == "home" && r.pins[0] == 0 && r.at - self.since < 9_000_000 {
                    self.automatic = true
                }
                if !matches!(r.port.as_str(), "home" | "3" | "transition") {
                    self.cancelled = true
                }
            }
            Away::Receiver => {
                if r.port != "3" {
                    self.cancelled = true
                }
                if r.pins[1] == 0
                    && r.away() == Some(Away::Receiver)
                    && r.menu[0] == "tv_speaker"
                    && r.at - self.since < 9_000_000
                {
                    self.automatic = true
                }
                if !matches!(r.menu[0].as_str(), "external_arc" | "tv_speaker") {
                    self.cancelled = true
                }
            }
            _ => {
                if r.port != "3" {
                    self.cancelled = true
                }
            }
        }
        if r.pins == [1, 1] {
            self.up.get_or_insert(r.at);
        } else {
            self.up = None;
        }
    }
    fn automatic_action(&self, r: &Route, f: &Frame) -> Option<Away> {
        if self.cancelled
            || self.issued
            || !self.automatic
            || r.pins != [1, 1]
            || self.up.is_none_or(|up| r.at - up < 620_000)
        {
            return None;
        }
        match self.kind {
            Away::Active if r.port == "home" && r.menu == ORDINARY && f.output(true) => {
                Some(self.kind)
            }
            Away::Receiver
                if r.port == "3"
                    && r.menu[0] == "tv_speaker"
                    && r.menu[1..] == ORDINARY[1..]
                    && f.outputs.2[..3] == ["0", "0", "1"]
                    && f.outputs.3[0] == "Off" =>
            {
                Some(self.kind)
            }
            _ => None,
        }
    }
    fn reconnect(&mut self, r: &Route, f: &Frame) -> Result<()> {
        if let Some(choice) = self.automatic_action(r, f) {
            check(
                foreground()? == r.port && pins()? == r.pins && menu()? == r.menu,
                "user changed selection",
            )?;
            self.issued = true;
            match choice {
                Away::Active => profile::launch(3)?,
                Away::Receiver => {
                    let v = luna(
                        "menu",
                        json!({"category":"sound","keys":["prevSoundOutput"]}),
                    )?;
                    check(
                        v["settings"]["prevSoundOutput"] == "external_arc",
                        "speaker selected manually",
                    )?;
                    luna(
                        "setting",
                        json!({"category":"sound","settings":{"soundOutput":"external_arc"}}),
                    )?;
                }
                _ => return Err("unexpected automatic choice"),
            }
        }
        Ok(())
    }
    // A menu On reply preceded physical Off by about 1.2 s in the C5
    // recordings. That old On is never proof of a new connection.
    fn off_seen(&mut self, back: u64, stamp: u64, state: &str, count: u64) -> Result<bool> {
        check(
            self.reduced && matches!(state, "On" | "Off"),
            "missing reduction",
        )?;
        if !self.off {
            check(
                count == self.count && stamp >= back && stamp - back < 3_000_000,
                "no confirmed physical Off",
            )?;
            self.off = state == "Off";
        }
        Ok(self.off)
    }
    fn pre_activate(
        &mut self,
        e: &mut Engine<'_>,
        r: &Route,
        f: &Frame,
        count: u64,
    ) -> Result<bool> {
        let back = self.returned.ok_or("unobserved eARC return")?;
        check(
            matches!(
                f.edid.as_str(),
                profile::NEW3
                    | STOCK3
                    | "0012be7a31ff7b1c5043535c287808c14414e1495b950f03fef47bcd934fea3e"
                    | "08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415"
            ),
            "unrecognized eARC return",
        )?;
        if !self.off_seen(back, f.end, &f.outputs.3[0], count)? {
            return Ok(false);
        }
        if count == self.count
            && f.outputs.3[0] == "Off"
            && f.edid == profile::NEW3
            && r.issued > back + 1_400_000
            && r.issued < back + 7_900_000
            && f.outputs.1[..4] == ["0", "0", "0", "1"]
            && f.outputs.2[..3] == ["1", "1", "0"]
            && matches!(f.outputs.2[3].as_str(),"PCM"|"Pass-Through")
            // LG exposes arcActivation before getARCEDIDInfo has refreshed
            // the full templates. Only use it to arm the provisional window.
            && luna("state",json!({})).is_ok_and(|v|v["arcActivation"]=="eARC")
        {
            let end = now();
            if end - r.issued < 700_000
                && end < back + 7_900_000
                && number("/sys/module/earc_route/parameters/hd_status_accepts")? == count
            {
                e.event(
                    "arm",
                    json!({"window":{"sample":r.issued,"armed":end,"back":back,"count":count}}),
                )?;
                if !self.armed {
                    report(&json!({"armed_after":end-back,"owner":e.id}))?;
                }
                self.armed = true;
            }
        }
        if count == self.count {
            return Ok(!self.armed && f.output(true));
        }
        check(
            count == self.count + 1 && f.edid == profile::NEW3,
            "wrong eARC callback count",
        )?;
        let route = f.route("3", &r.menu, r.pins, count)?;
        if self.armed {
            if self.first.is_none() || (!self.on && f.outputs.3[0] == "On") {
                e.event("candidate", json!({"observed":f.end,"route":route}))?;
                self.first.get_or_insert(f.end);
                self.on = f.outputs.3[0] == "On";
            }
            check(
                now() - self.first.ok_or("missing candidate")? < 1_300_000,
                "expired callback",
            )?;
            if !self.on {
                return Ok(false);
            }
            check(
                luna("state", json!({}))?["arcActivation"] == "eARC"
                    && menu()? == ORDINARY
                    && pins()? == [1, 1]
                    && foreground()? == "3",
                "unstable handover",
            )?;
            let fresh = Frame::read(3)?;
            check(
                fresh.owner == e.id
                    && fresh.output(true)
                    && fresh.hdmi[2..4] == f.hdmi[2..4]
                    && counters()?["hd_status_accepts"] == count,
                "stale handover",
            )?;
            e.event(
                "confirm",
                json!({"route":fresh.route("3",&r.menu,r.pins,count)?}),
            )?;
        } else {
            check(f.output(true), "unarmed eARC callback")?;
            let ans = e.event("route", json!({"route":route}))?;
            check(
                matches!(ans["action"].as_str(), Some("core" | "hd")),
                "handover stream unavailable",
            )?;
        }
        let lines = driver::log(back)?;
        let proof = e.event(
            "proof",
            json!({"start":back,"slot":0,"codec":f.hdmi[2],"log":lines}),
        )?;
        check(proof["action"] == "verified", "unconfirmed callback")?;
        report(&json!({"return":proof,"early":self.armed}))?;
        Ok(true)
    }
    fn repair(&mut self, e: &mut Engine<'_>, r: &Route, f: &Frame, count: u64) -> Result<bool> {
        if self.cancelled || self.kind == Away::Other {
            return Ok(true);
        }
        if r.at < self.next || !f.output(true) || !matches!(f.edid.as_str(), STOCK3 | profile::NEW3)
        {
            return Ok(false);
        }
        check(
            r.pins == [1, 1]
                && r.port == "3"
                && r.menu == ORDINARY
                && r.display == ["on", "4k"]
                && f.owner == e.id,
            "rejoin topology",
        )?;
        if self.kind == Away::Earc {
            return Ok(f.edid == profile::NEW3 && receiver().is_ok_and(|v| v.0));
        }
        if self.job.is_none() {
            self.count = count;
        }
        let start = *self.job.get_or_insert(f.outputs.0);
        let answer=e.event("repair",json!({"current":count,"check":{"start":start,"kind":self.kind.name(),"count":self.count,
 "port":"3","profile":f.edid,"pins":r.pins,"menu":r.menu[..3],"measured":f.outputs.0,"optical":f.outputs.1[..4],"output":f.outputs.2[..3],"earc":f.outputs.3[0]}}))?;
        match answer["action"].as_str() {
            Some("publish") => {
                check(
                    answer["port"] == 3
                        && answer["block"] == "320f7f071507505706003d1ec05f7e07675400"
                        && f.edid == STOCK3,
                    "wrong repair target",
                )?;
                let verify = Snapshot::read()?;
                check(
                    verify.owner == e.id
                        && verify.front == "3"
                        && verify.enhanced
                        && verify.services == e.base.services
                        && verify.cache == e.base.cache
                        && verify.ports[0] == e.base.ports[0]
                        && verify.ports[1] == e.base.ports[1]
                        && verify.ports[3] == crate::arc::WIDE[3]
                        && verify.display == e.base.display
                        && verify.receiver == e.base.receiver
                        && counters()?["hd_status_accepts"] == count,
                    "unowned repair",
                )?;
                profile::publish(e.base, 3, STOCK3, false, e.id)?;
                self.next = now() + 200_000;
                Ok(false)
            }
            Some("rejoin") => Ok(true),
            Some("observe") => Ok(false),
            _ => Err("repair rejected"),
        }
    }
}

fn poll_source(rx: &Receiver<String>, last: &mut u64) -> Result<bool> {
    loop {
        match rx.try_recv() {
            Ok(x) if x == "tick" => *last = now(),
            Ok(x) if x == "stop" => return Ok(false),
            Err(TryRecvError::Empty) => break,
            _ => return Err("resident connection closed"),
        }
    }
    check(now() - *last < 4_000_000, "resident host expired")?;
    Ok(true)
}
fn verify_status(
    e: &mut Engine<'_>,
    route: &Route,
    f: &Frame,
    count: u64,
    after: u64,
) -> Result<u64> {
    let fresh = f.route(&route.port, &route.menu, route.pins, count)?;
    let answer = e.event("route", json!({"route":fresh}))?;
    if answer["renew"] == true {
        e.beat()?;
    }
    if !matches!(answer["action"].as_str(), Some("core" | "hd")) {
        return Ok(0);
    }
    check(
        f.output(true) && f.outputs.2[3] == "Pass-Through",
        "muted carrier",
    )?;
    let slot = f
        .decoders
        .iter()
        .position(|d| d[1] == "1" && d[5] == "1" && d[2] == "0")
        .ok_or("active decoder")?;
    let logs = driver::log(after)?;
    let result = e.event(
        "proof",
        json!({"start":after,"slot":slot,"codec":f.hdmi[2],"log":logs}),
    )?;
    report(
        &json!({"format":result["codec"],"callback":result["callback"],"count":count,"owner":e.id}),
    )?;
    result["callback"].as_u64().ok_or("output status")
}
pub(super) fn monitor(
    e: &mut Engine<'_>,
    rx: &Receiver<String>,
    cycle: bool,
    toggle: bool,
) -> Result<()> {
    check(e.base.enhanced, "requires eARC")?;
    let mut host = now();
    let mut last = host;
    let mut seen = if cycle { 1 } else { 0 };
    let mut step = 0;
    let mut changed = now();
    let mut restored = None;
    let mut gap: Option<Gap> = None;
    let mut since = if cycle { now() } else { e.start };
    let mut provisional = None;
    let mut optical_source = None;
    let mut last_core = None;
    let mut previous_port = if cycle { "3" } else { "1" }.to_owned();
    let mut protection = None;
    let mut previous = None;
    report(&json!({"resident":true,"owner":e.id}))?;
    while poll_source(rx, &mut host)? {
        if cycle {
            check(now() - e.start < 33_000_000, "switch deadline")?;
            if toggle && step == 0 {
                check(
                    menu()? == ORDINARY && foreground()? == "3" && pins()? == [1, 1],
                    "toggle precondition",
                )?;
                protection = Some(guard::armed_guard("--c5-setting-guard")?);
                profile::toggle(false)?;
                step = 1;
                changed = now();
            } else if toggle && step == 1 && now() - changed >= 4_950_000 {
                check(
                    gap.as_ref().is_some_and(|g| g.kind == Away::Earc) && seen == 1,
                    "eARC Off unobserved",
                )?;
                protection
                    .take()
                    .ok_or("settings guard")?
                    .finish("restored")?;
                step = 2;
                restored = Some((0, 0));
                changed = now();
            } else if !toggle && step == 0 {
                profile::launch(1)?;
                step = 1;
                changed = now();
            } else if !toggle && step == 1 && now() - changed >= 3_600_000 {
                check(
                    foreground()? == "1" && seen == 1,
                    "unexpected acceptance away",
                )?;
                profile::launch(3)?;
                step = 2;
                changed = now();
            }
        }
        let route = Route::read()?;
        e.event(
            "menu",
            json!({"since":last,"issued":route.issued,"reply":route.at,"retried":false}),
        )?;
        last = route.at;
        let count = e.stats()?["hd_status_accepts"];
        let f = Frame::read(if route.port == "1" { 1 } else { 3 })?;
        if toggle {
            let sample = json!([
                route.menu[2],
                f.outputs.3[0],
                f.hdmi[2],
                &f.edid[..8],
                count
            ]);
            if previous.as_ref() != Some(&sample) {
                report(&json!({"observation":sample,"after_change":now()-changed}))?;
                previous = Some(sample);
            }
        }
        check(
            f.owner == e.id && count >= seen && count - seen <= 1,
            "resident counter changed",
        )?;
        let away = if route.port == "3" && route.menu[2] == "off" {
            Some(Away::Earc)
        } else {
            route.away()
        };
        if !cycle && route.pins == [1, 1] && matches!(route.port.as_str(), "1" | "3") {
            let p = if route.port == "1" { 1 } else { 3 };
            let optical_now = route.menu == optical::OPTICAL;
            if count == seen
                && seen > 0
                && optical::input_owner(&f, p, "DTS")
                && ((optical_now && optical::isolated(&f) && f.outputs.1[4] == "Pass-Through")
                    || (route.menu == ORDINARY
                        && f.output(true)
                        && f.outputs.2[3] == "Pass-Through"))
            {
                last_core = Some((f.end, outputs::slot(&f, p)?, p, optical_now, seen));
            } else if count > seen && (optical_now || route.menu == ORDINARY) {
                if let Some((at, slot, old_port, from, n)) = last_core.take() {
                    if p == old_port && from != optical_now && n == seen && f.end - at < 1_500_000 {
                        outputs::consume_crossing(e, at, slot, optical_now, count)?;
                        seen = count;
                        since = now();
                        provisional = None;
                        if let Some(g) = gap.as_mut() {
                            g.count = count
                        }
                    }
                }
            }
        }
        if let Some(kind) = away {
            if gap.is_none() {
                let mut job = Gap::new(kind, route.at, seen);
                if previous_port != "3" {
                    job.cancelled = true;
                }
                gap = Some(job);
                report(&json!({"suspended":kind.name(),"owner":e.id}))?;
            }
        }
        if let Some(g) = gap.as_mut() {
            g.detour(&route);
            if !cycle
                && g.kind == Away::Optical
                && away == Some(Away::Optical)
                && route.pins == [1, 1]
                && matches!(route.port.as_str(), "1" | "3")
                && optical::isolated(&f)
            {
                let port = if route.port == "1" { 1 } else { 3 };
                let links = ports()?;
                if !optical_profile::limited(1, &links[0])
                    || !optical_profile::limited(3, &links[2])
                {
                    check(
                        count == seen && g.count == seen && now() - g.since < 12_000_000,
                        "unqualified optical transition",
                    )?;
                    if now() - g.since >= 650_000 {
                        outputs::prepare(e, || Ok(()))?;
                        report(&json!({"optical_profile":true,"owner":e.id}))?;
                        optical_source = Some((port, now()));
                        last = now();
                    }
                    e.beat()?;
                    sleep(105);
                    continue;
                }
                if optical_source.is_none_or(|(p, _)| p != port) {
                    optical_source = Some((port, g.since));
                }
                if count > seen {
                    let since = optical_source.ok_or("no optical source")?.1;
                    let t = *provisional.get_or_insert(now());
                    check(now() - t < 1_500_000, "unverified optical callback")?;
                    if optical::input_owner(&f, port, "DTS")
                        && f.outputs.1[4] == "Pass-Through"
                        && now() - t > 180_000
                    {
                        let cb = outputs::optical_proof(e, &f, port, since, count)?;
                        optical_source = Some((port, cb));
                        seen = count;
                        g.count = count;
                        provisional = None;
                    }
                } else {
                    check(
                        !f.clocked() || !matches!(f.hdmi[2].as_str(), "DTS_HD" | "DTS_HD_HRA"),
                        "HD on optical input",
                    )?;
                    e.beat()?;
                }
                sleep(95);
                continue;
            }
            optical_source = None;
            if !g.cancelled {
                g.reconnect(&route, &f)?;
            }
            if away.is_some() {
                check(
                    count == seen && now() - g.since < 110_000_000,
                    "DTS accepted during suspension",
                )?;
                if g.kind == Away::Earc {
                    g.off |= f.outputs.3[0] == "Off";
                    g.reduced |= matches!(
                        f.edid.as_str(),
                        "0012be7a31ff7b1c5043535c287808c14414e1495b950f03fef47bcd934fea3e"
                            | "08cd84dc0e43740cb014213995a46cb130e30e083e9f15ff593089e5e699f415"
                    );
                }
                let answer = e.event(
                    "route",
                    json!({"route":f.route("other",&route.menu,route.pins,count)?}),
                )?;
                if answer["renew"] == true {
                    e.beat()?;
                }
                sleep(85);
                continue;
            }
            g.returned.get_or_insert(route.at);
            if g.kind == Away::Optical
                && route.menu == ORDINARY
                && route.pins == [1, 1]
                && f.output(true)
                && receiver().is_ok_and(|r| r.0)
                && outputs::rejoin(e)?
            {
                last = now();
                continue;
            }
            if g.kind == Away::Earc && !g.cancelled && seen == g.count {
                if !g.pre_activate(e, &route, &f, count)? {
                    sleep(35);
                    continue;
                }
                if count > seen {
                    report(
                        &json!({"earc_handover":true,"owner":e.id,"count":count,"early":g.armed,"confirmed":now()}),
                    )?;
                    since = now();
                    seen = count;
                }
            }
            if !g.cancelled && !g.repair(e, &route, &f, count)? {
                check(
                    now() - g.returned.unwrap_or(route.at) < 16_000_000,
                    "rejoin deadline",
                )?;
                sleep(105);
                continue;
            }
            report(&json!({"rejoined":g.kind.name(),"owner":e.id,"cancelled":g.cancelled}))?;
            gap = None;
            // A completed recovery invalidates the top-of-loop row. Always re-read.
            continue;
        }
        if count > seen {
            let t = *provisional.get_or_insert(now());
            check(now() - t < 1_450_000, "unconfirmed status")?;
            if f.output(true) && f.outputs.2[3] == "Pass-Through" && now() - t > 180_000 {
                let cb = verify_status(e, &route, &f, count, since)?;
                if cb > 0 {
                    since = cb;
                    seen = count;
                    provisional = None;
                }
            }
        } else {
            let a = e.event(
                "route",
                json!({"route":f.route(&route.port,&route.menu,route.pins,count)?}),
            )?;
            if a["renew"] == true {
                e.beat()?;
            }
        }
        if cycle && route.port == "1" && f.pcm(true) && step == 1 && restored.is_none() {
            report(&json!({"away_pcm":true}))?;
            restored = Some((0, 0));
        }
        if cycle
            && step == 2
            && seen == 2
            && route.port == "3"
            && f.output(true)
            && f.clocked()
            && f.outputs.2[3] == "Pass-Through"
            && matches!(f.hdmi[2].as_str(), "DTS" | "DTS_HD")
        {
            let uf = f.underflow()?;
            if let Some((t, u)) = restored {
                if t == 0 || u != uf {
                    restored = Some((now(), uf))
                } else if now() - t > 2_500_000 {
                    report(
                        &json!({"resumed":f.hdmi[2],"owner":e.id,"count":seen,"steady_us":now()-t,"underflow":uf}),
                    )?;
                    return Ok(());
                }
            }
        }
        previous_port = route.port;
        sleep(140);
    }
    check(!cycle, "host interrupted switch")?;
    check(
        gap.is_none() && provisional.is_none(),
        "exit during unresolved handover",
    )?;
    e.event("close", json!({}))?;
    Ok(())
}
#[cfg(test)]
mod tests {
    use super::*;
    fn normal() -> Route {
        Route {
            port: "3".to_string(),
            pins: [1, 1],
            menu: ORDINARY.map(str::to_owned),
            display: ["on".into(), "4k".into()],
            issued: 110,
            at: 200,
        }
    }
    #[test]
    fn menu_leads_hardware() {
        let mut g = Gap::new(Away::Earc, 0, 1);
        let back = 5_094_157;
        assert!(g.off_seen(back, back, "On", 1).is_err());
        g.reduced = true;
        assert!(!g.off_seen(back, back, "On", 1).unwrap());
        assert!(g.off_seen(back, back + 50, "On", 2).is_err());
        assert!(g.off_seen(back, back + 3_000_000, "Off", 1).is_err());
        assert!(g.off_seen(back, 6_308_627, "Off", 1).unwrap());
        assert!(g.off_seen(back, 11_541_710, "On", 2).unwrap());
    }
    #[test]
    fn settings() {
        let mut r = normal();
        assert!(r.away().is_none());
        for (k, x, a) in [
            (0, "bt_soundbar", Away::Bluetooth),
            (0, "external_optical", Away::Optical),
            (0, "tv_speaker", Away::Speaker),
            (1, "pcm", Away::OutputPcm),
            (1, "auto", Away::Auto),
            (2, "off", Away::Earc),
            (3, "pcm", Away::InputPcm),
        ] {
            r.menu = ORDINARY.map(str::to_owned);
            r.menu[k] = x.to_owned();
            assert_eq!(r.away(), Some(a));
        }
        r = normal();
        r.display[1] = "off".into();
        assert_eq!(r.away(), Some(Away::Deep));
        r = normal();
        r.display[0] = "off".into();
        assert_eq!(r.away(), Some(Away::Game));
    }
    #[test]
    fn defer_to_user() {
        let mut r = normal();
        r.port = "home".into();
        r.pins[0] = 0;
        let mut g = Gap::new(Away::Active, 110, 1);
        g.detour(&r);
        assert!(g.automatic && !g.cancelled);
        r.port = "2".into();
        g.detour(&r);
        assert!(g.cancelled);
        r = normal();
        r.pins[1] = 0;
        r.menu[0] = "tv_speaker".into();
        let mut g = Gap::new(Away::Receiver, 110, 0);
        g.detour(&r);
        assert!(g.automatic);
        r.menu[0] = "external_optical".into();
        g.detour(&r);
        assert!(g.cancelled);
    }
}
