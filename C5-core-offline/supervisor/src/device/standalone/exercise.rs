//! Lab-only transaction on an idle, previously measured dynamic input.
//! No driver or model change. The active input remains on stock PCM.
//! The same executable runs an independent, finite release process.
use super::*;

const CORE3: &str = "891304a285b4099fddf4a12ab9f906c2d13cb46ae49e0361e90ad7438bc97b14";
const FULL: &str = "320f7f071507505706003d1ec05f7e07675400";
const LIMITED: &str = "2f0f7f071507505706003d04c0675400";

#[derive(Debug, PartialEq, Eq)]
enum Stage {
    Original,
    Both,
    Core,
}

struct Trial {
    base: Snapshot,
    number: usize,
    both: Edit,
    core: Edit,
}

fn stage(digest: &str, both: &Edit, core: &Edit) -> Result<Stage> {
    check(
        both.before == core.before
            && both.original == core.original
            && both.after != core.after
            && both.after != both.before
            && core.after != core.before,
        "invalid trial targets",
    )?;
    if digest == both.before {
        Ok(Stage::Original)
    } else if digest == both.after {
        Ok(Stage::Both)
    } else if digest == core.after {
        Ok(Stage::Core)
    } else {
        Err("profile belongs to LG or another owner")
    }
}

fn select(v: &View) -> Result<&Port> {
    check(
        v.model == "TrueHD"
            && v.driver == 0
            && v.transport
            && v.output.route == Route::Earc
            && v.output.hd
            && v.output.receiver.measured_pair
            && v.output.confirmed,
        "inactive test route",
    )?;
    let active = v
        .front
        .parse::<usize>()
        .map_err(|_| "HDMI foreground required")?;
    check(
        (1..=4).contains(&active) && v.output.sink.is_some_and(|p| p != active),
        "invalid foreground",
    )?;
    let mut choices = v.ports.iter().filter(|p| {
        p.present
            && p.number != active
            && Some(p.number) != v.output.sink
            && p.role == "dynamic_hd_candidate"
    });
    let p = choices.next().ok_or("no inactive candidate")?;
    check(choices.next().is_none(), "multiple inactive candidates")?;
    Ok(p)
}

impl Trial {
    fn capture() -> Result<Self> {
        system()?;
        let base = Snapshot::read()?;
        base.stock()?;
        check(base.enhanced, "exercise requires eARC")?;
        let view = observe()?;
        let p = select(&view)?;
        let number = p.number;
        // This experiment only. The planner and observer have no source
        // device assumptions. Do not exercise a new installation by accident.
        check(
            view.front == base.front && p.digest == STOCK3 && number == 3,
            "unmeasured secondary input",
        )?;
        let b = edid_bytes(&text(&format!(
            "/proc/lg/hdmi20/port{}/edid",
            driver_index(number)?
        ))?)?;
        let both = p.edit.clone().ok_or("missing proposed profile")?;
        let core = edid::plan(number, &b, Offer::Core)?;
        check(
            stage(&sha(&b), &both, &core)? == Stage::Original
                && both.before == STOCK3
                && both.original == profile::EARLY
                && both.speaker == "835f0000"
                && both.target == FULL
                && both.after == profile::NEW3
                && core.target == LIMITED
                && core.after == CORE3,
            "unexpected generated profiles",
        )?;
        Ok(Self {
            base,
            number,
            both,
            core,
        })
    }
    fn check(&self, want: Stage) -> Result<()> {
        let mut s = Snapshot::read()?;
        let x = &mut s.ports[self.number - 1];
        check(
            stage(x, &self.both, &self.core)? == want,
            "trial profile changed",
        )?;
        x.clone_from(&self.both.before);
        check(
            s == self.base && Frame::read(1)?.pcm(true),
            "trial baseline changed",
        )
    }

    fn request(&self, prior: &str, desired: &str, block: &str) -> Result<()> {
        // Prepare and compare as close to the operation as possible. No
        // per-port selector, other menu property or configuration is set.
        let value = json!({"earc_audio":block,"hpd_reset":true}).to_string();
        check(edid(self.number)? == prior, "profile precondition")?;
        let result = luna(
            "publish",
            json!({"id":format!("HDMI_{}",self.number),"values":value}),
        );
        let until = now() + 3_000_000;
        loop {
            let digest = edid(self.number)?;
            if digest == desired {
                return Ok(());
            }
            check(digest == prior, "unexpected HDMI profile")?;
            if now() >= until {
                return result.and(Err("profile readback expired"));
            }
            sleep(90)
        }
    }
    fn release(&self) -> Result<()> {
        let seen = edid(self.number)?;
        match stage(&seen, &self.both, &self.core)? {
            Stage::Original => return Ok(()),
            Stage::Both | Stage::Core => {}
        }
        // Never restore using another receiver's template, or after an
        // unrelated service restart. A new stock profile is not ours.
        check(
            services()? == self.base.services
                && model()? == self.base.model
                && receiver()?.1 == self.base.receiver,
            "release generation changed",
        )?;
        profile::dynamic(&controls()?, true, self.number)?;
        self.request(&seen, &self.both.before, &self.both.original)
    }
}
pub(in crate::device) fn release_guard(apply: bool) -> Result<()> {
    let trial = Trial::capture()?;
    let rx = guard::receive(std::io::stdin())?;
    guard::armed(&rx)?;
    let t = now();
    let why = guard::await_release(&rx, t, t + 48_000_000, 16_000_000);
    // Account for a worker disappearing while EIM still has its request.
    if apply {
        if why != "release" {
            sleep(4400);
        }
        let mut released = trial.release();
        if released.is_err() {
            sleep(900);
            released = trial.release();
        }
        released?;
    }
    check(
        edid(trial.number)? == trial.both.before,
        "profile release readback",
    )?;
    guard::say(if why == "lost" {
        "recovered"
    } else {
        "restored"
    })
}

// Both samples are collected by the C5. No laptop command, player heartbeat,
// SSH input or external timing is consulted after launch.
pub(in crate::device) fn exercise(apply: bool) -> Result<()> {
    let t = Trial::capture()?;
    let mut g = guard::armed_guard(if apply {
        "--c5-edid-release"
    } else {
        "--c5-edid-dry-release"
    })?;
    let start = now();
    let result = (|| {
        t.check(Stage::Original)?;
        sleep(750);
        t.check(Stage::Original)?;
        if !apply {
            return Ok(());
        }
        let mut previous = &t.both.before;
        for (label, edit, expected) in [
            ("core_hd", &t.both, Stage::Original),
            ("core", &t.core, Stage::Both),
        ] {
            t.check(expected)?;
            check(now() - start < 24_000_000, "exercise expired")?;
            g.send("tick")?;
            t.request(previous, &edit.after, &edit.target)?;
            let changed = now();
            let mut up = None;
            loop {
                let tm = now();
                check(
                    tm - changed < 3_800_000 && edid(t.number)? == edit.after,
                    "source did not settle",
                )?;
                if link_pair(
                    t.number,
                    t.base.receiver["port"].as_u64().ok_or("receiver port")? as usize,
                )? == [1, 1]
                {
                    if tm - *up.get_or_insert(tm) >= 620_000 {
                        break;
                    }
                } else {
                    up = None;
                }
                sleep(100)
            }
            g.send("tick")?;
            let until = now() + 6_000_000;
            let mut samples = 0usize;
            while now() < until {
                t.check(if label == "core" {
                    Stage::Core
                } else {
                    Stage::Both
                })?;
                samples += 1;
                sleep(450)
            }
            check(samples >= 2, "insufficient HDMI checks")?;
            report(
                &json!({"offer":label,"edid":edit.after,"samples":samples,"elapsed_us":now()-changed}),
            )?;
            previous = &edit.after;
        }
        Ok(())
    })();
    // Close the controller pipe deliberately. Require an independent
    // release even when the worker cannot give the guard a stop command.
    g.disconnect()?;
    sleep(1100);
    t.check(Stage::Original)?;
    result?;
    report(
        &json!({"exercise":apply,"port":t.number,"independent_release":true,"stock":true,"elapsed_us":now()-start}),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    fn sample(after: &str) -> Edit {
        Edit {
            before: "stock".into(),
            original: "old".into(),
            after: after.into(),
            target: "new".into(),
            speaker: String::new(),
        }
    }
    #[test]
    fn restore_only_our_exact_pair() {
        let full = sample("full");
        let mut core = sample("limited");
        assert_eq!(stage("stock", &full, &core), Ok(Stage::Original));
        assert_eq!(stage("full", &full, &core), Ok(Stage::Both));
        assert_eq!(stage("limited", &full, &core), Ok(Stage::Core));
        assert!(stage("new-lg", &full, &core).is_err());
        assert!(stage("full", &full, &full).is_err());
        core.before = "other".into();
        assert!(stage("limited", &full, &core).is_err());
    }
}
