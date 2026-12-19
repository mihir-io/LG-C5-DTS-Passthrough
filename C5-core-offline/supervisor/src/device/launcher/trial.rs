//! Bounded tests with a temporary installation. The two observers never
//! claim a receipt, insert a diagnostic, start a decoder or change a setting.
use super::*;

fn one(locked: &Locked) -> Result<Config> {
    let c = disk(locked.ready())?.ok_or("no trial permission")?;
    check(c.cycle == Cycle::Once, "trial requires one attempt")?;
    Ok(c)
}

pub(super) fn observer() -> Result<()> {
    let locked = disk(store()?.lock())?;
    let c = one(&locked)?;
    eprintln!("owner entry {}", now());
    let tv = startup::Tv::open();
    stage()?;
    tv.preview(c.policy);
    let mut pipe = Pipe(receive(std::io::stdin())?);
    say("ready")?;
    check(pipe.read(5)? == "begin", "observer handshake")?;
    pipe.send(c.policy.name())?;
    for _ in 0..96 {
        let msg = pipe.read(32)?;
        if msg == "finish" {
            return check(one(&locked)? == c && absent()?, "observer changed state");
        }
        let ticket = msg.strip_prefix("observe ").ok_or("observer message")?;
        check(one(&locked)? == c, "trial cancelled")?;
        let valid = (|| {
            let candidate = tv.identify(c.policy)?;
            candidate.describe("owner");
            check(startup::Tv::ticket(&candidate)? == ticket, "new session")?;
            tv.verify(&candidate)?;
            driver::compatible()?;
            tv.verify(&candidate)?;
            pipe.send("matched")?;
            let controller_window = tv.verify(&candidate);
            check(pipe.read(6)? == "repeat", "no repeat request")?;
            controller_window?;
            tv.verify(&candidate)
        })();
        if let Err(reason) = valid {
            eprintln!("owner declined {} {reason}", now());
            pipe.send("changed")?;
        } else {
            pipe.send("verified")?;
        }
    }
    Err("observation count")
}

pub(super) fn observe() -> Result<()> {
    let start = now();
    let locked = disk(store()?.lock())?;
    let c = one(&locked)?;
    eprintln!("observer entry {start} {}", c.policy.name());
    let (_stage, mut g, tv) = startup_pair(locked, Guard::observe_owner_pending)?;
    let mut listener = startup::Listener::new(c.policy);
    let mut initial = listener.sample(&tv)?;
    g.expect("ready", 9500)?;
    g.send("begin")?;
    g.expect(c.policy.name(), 4000)?;
    let mut verified = false;
    while now() - start < 24_000_000 {
        let candidate = match initial.take() {
            Some(c) => c,
            None => match listener.sample(&tv)? {
                Some(c) => c,
                None => {
                    sleep(120);
                    continue;
                }
            },
        };
        candidate.describe("controller");
        g.send(&format!("observe {}", startup::Tv::ticket(&candidate)?))?;
        match g.reply(10000)?.as_str() {
            "changed" => continue,
            "matched" => (),
            _ => return Err("observer handshake failed"),
        }
        let check_again = tv.verify(&candidate);
        g.send("repeat")?;
        let second = g.reply(6000)?;
        if let Err(reason) = check_again {
            eprintln!("controller declined {} {reason}", now());
            continue;
        }
        if second == "verified" {
            candidate.describe("both verified");
            verified = true;
            break;
        }
        check(second == "changed", "observer result")?;
    }
    g.send("finish")?;
    g.join_exit()?;
    check(
        one(&disk(store()?.lock())?)? == c && absent()? && verified,
        "no verified observation",
    )
}

// The trial timeout may never renew a recurring permission. Only the
// regular explicit stop and verified release path can do that. An expired
// pair test latches Disable, which still waits for safe retirement.
pub(super) fn bounded(cycle: Cycle) -> Result<()> {
    let locked = disk(store()?.lock())?;
    let Some(c) = disk(locked.ready())? else {
        // A spent first boot must take the normal reconciliation path.
        check(cycle == Cycle::Recurring, "no trial permission")?;
        return disk(locked.reconcile(restore_model)).map(drop);
    };
    check(c.cycle == cycle, "trial cycle mismatch")?;
    drop(locked);
    eprintln!("trial entry {} {}", now(), c.policy.name());
    let stop = store()?;
    let (limit, request) = match cycle {
        Cycle::Once => (140_000, Request::Stop),
        Cycle::Recurring => (180_000, Request::Disable),
    };
    disk(std::thread::Builder::new().spawn(move || {
        sleep(limit);
        if stop.request().ok() == Some(Request::Run) {
            let _ = stop.signal(request);
        }
    }))?;
    supervise()?;
    eprintln!("trial complete {}", now());
    Ok(())
}

// Reproduce a process exit after the durable claim but before touching the
// audio driver. A new invocation must see the spent receipt and reconcile.
pub(super) fn interrupt() -> Result<()> {
    system()?;
    model_ok(true)?;
    package::verify()?;
    let locked = disk(store()?.lock())?;
    let c = one(&locked)?;
    let _spent = disk(locked.claim(c, |_| Ok(())))?;
    report(&json!({"spent_without_load":absent()?}))
}
