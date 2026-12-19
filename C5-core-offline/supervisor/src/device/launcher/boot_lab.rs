//! RAM-only reproduction of a source preceding both processes at boot.
//! Compiled out of normal releases. Never open or modify an installation.
use super::*;

fn permit(path: &std::path::Path) -> Result<Store> {
    system()?;
    check(
        path.parent() == Some(std::path::Path::new("/tmp"))
            && path
                .file_name()
                .is_some_and(|n| n.to_string_lossy().starts_with("c5-rust.launch-")),
        "lab RAM stage",
    )?;
    disk(Store::open(
        path,
        format!("lab-once-{}", sha(&raw("/proc/self/exe", 4_000_000)?)),
        0,
    ))
}

pub(super) fn child() -> Result<()> {
    let exe = disk(std::env::current_exe())?;
    let d = permit(exe.parent().ok_or("lab directory")?)?;
    let locked = disk(d.lock())?;
    let c = disk(locked.ready())?.ok_or("missing lab receipt")?;
    check(c.cycle == Cycle::Once, "one attempt only")?;
    let tv = startup::Tv::open();
    stage()?;
    let mut pipe = Pipe(receive(std::io::stdin())?);
    say("ready")?;
    check(pipe.read(5)? == "begin", "lab handshake")?;
    owner_loop(locked, &tv, &mut pipe)
}

pub(in crate::device) fn run(
    expected: &str,
    rejected: u64,
    policy: Policy,
    extra: bool,
) -> Result<()> {
    // The harness knows the time and identity only to arrange the delay and
    // veto a mismatched attempt. Neither is provided to either detector.
    let due = rejected + if extra { 13_282_163 } else { 13_032_163 };
    sleep(due.saturating_sub(now()).div_ceil(1000));
    let entry = now();
    check((due..due + 250_000).contains(&entry), "missed target gap")?;
    let tv = startup::Tv::open();
    let stage = Stage::lab()?;
    let dir = stage.worker();
    let directory = dir.parent().ok_or("trial stage")?;
    let d = permit(directory)?;
    let config = Config {
        policy,
        cycle: Cycle::Once,
    };
    disk(disk(permit(directory)?.lock())?.prepare(config, || Ok(())))?;
    let mut g = Guard::launch_lab(&stage)?;
    let result = (|| {
        g.send("begin")?;
        g.expect(policy.name(), 3000)?;
        g.send("tick")?;
        g.expect("listening", 3000)?;
        let mut listener = startup::Listener::new(policy);
        let c = listener.sample(&tv)?.ok_or("no startup candidate")?;
        check(startup::Tv::ticket(&c)? == expected, "changed fixture")?;
        report(
            &json!({"entry_us":entry, "rejection_us":rejected,"policy":policy.name(),"identified_us":now()}),
        )?;
        g.send(&format!("check {}", startup::Tv::ticket(&c)?))?;
        g.expect("audited", 22000)?;
        report(&json!({"audit_ready_us":now()}))?;
        tv.verify(&c)?;
        g.send("confirmed")?;
        let ack = g.reply(17000)?;
        let id = ack
            .strip_prefix("active ")
            .and_then(|s| s.parse::<u64>().ok())
            .filter(|n| *n != 0)
            .ok_or("inactive trial driver")?;
        report(&json!({"driver_ready_us":now(),"id":id}))?;
        startup::resume(&tv, &c, id)?;
        startup::observe_lab(&c, id, &mut g)?;
        disk(d.signal(Request::Stop))?;
        for _ in 0..10 {
            g.send("tick")?;
            match g.reply(15000)?.as_str() {
                "stopped" => return Ok(()),
                "draining" => sleep(300),
                _ => return Err("unexpected retirement state"),
            }
        }
        Err("quiet route did not return")
    })();
    if let Err(reason) = result {
        let _ = report(&json!({"retry_error":reason,"at":now()}));
    }
    let joined = g.join_exit();
    check(absent()? && owner()? == 0, "trial still active")?;
    let spent = disk(d.status())? == Some(("spent", config));
    disk(d.signal(Request::Disable))?;
    disk(disk(d.lock())?.retire(|| Ok(())))?;
    report(&json!({"removed":joined.is_ok(),"absent":true,"spent":spent,"result":result}))?;
    result?;
    joined?;
    check(spent, "missing spent receipt")
}
