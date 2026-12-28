//! A receipt authorizes one LG key only. Never write the factory file.
//! Full-file hashes remain mandatory at first installation and activation.
//! Unrelated factory or main DB changes do not veto a one-key rollback.
use super::*;

const KEY: &str = "tv.model.edidType";
const FACTORY_PATH: &str = "/var/preferences/configd_factory_db.json";

fn one(v: &Value, values: &mut Vec<Option<String>>) {
    match v {
        Value::Object(items) => {
            for (name, field) in items {
                if name == KEY {
                    values.push(field.as_str().map(str::to_owned));
                } else {
                    one(field, values);
                }
            }
        }
        Value::Array(items) => {
            for entry in items {
                one(entry, values);
            }
        }
        _ => {}
    }
}
fn saved_value(data: &[u8]) -> Result<String> {
    match sha(data).as_str() {
        FACTORY => return Ok("TrueHD".to_owned()),
        profile::CHANGED => return Ok(profile::TRIAL.to_owned()),
        _ => (),
    }
    let doc = serde_json::from_slice::<Value>(data).map_err(|_| "unreadable factory data")?;
    let mut values = Vec::new();
    one(&doc, &mut values);
    match values.as_slice() {
        [Some(s)] => Ok(s.clone()),
        _ => Err("ambiguous saved HDMI model"),
    }
}
pub(super) fn restore_key(
    original: &str,
    mut read: impl FnMut() -> Result<(String, String)>,
    write: impl FnOnce(Value) -> Result<()>,
) -> Result<()> {
    // This release has one qualified starting profile. The value supplied
    // to the setter is always the verified value from installation.
    check(original == "TrueHD", "unsupported original model")?;
    let current = read()?;
    if current.0 == original && current.1 == original {
        return Ok(());
    }
    write(json!({"configs":{(KEY):original}}))?;
    let restored = read()?;
    check(
        restored.0 == original && restored.1 == original,
        "model restoration not confirmed",
    )
}
pub(super) fn restore(original: &str, manager: Option<&Locked>) -> std::io::Result<()> {
    let run = || -> Result<()> {
        system()?;
        check(owner()? == 0 && absent()?, "driver still active")?;
        let mut changed = false;
        restore_key(
            original,
            || Ok((model()?, saved_value(&raw(FACTORY_PATH, 1_999_999)?)?)),
            |request| {
                check(owner()? == 0 && absent()?, "driver reappeared")?;
                luna("model_set", request)?;
                changed = true;
                sleep(850);
                Ok(())
            },
        )?;
        trace::record(Milestone::ModelRestored);
        // A previous stop may already have restored the key without
        // refreshing the hardware. Verify even after activation is cleared.
        // A background rollback can restore the key but may not interrupt
        // an HDMI connection. A retry must also finish any pending eARC check.
        let Some(lock) = manager else {
            return standalone::verify_restored().map_err(|_| "HDMI restoration pending");
        };
        let manual = disk(lock.request())? == Request::Disable;
        if (!manual || !changed)
            && disk(lock.return_check())?.is_none()
            && standalone::verify_restored().is_ok()
        {
            return Ok(());
        }
        // Preserve the one-key recovery even on a changed firmware, but
        // never attempt a live refresh there.
        support::target()
            .and_then(|()| {
                if manual {
                    standalone::switch_all(lock, false)
                } else {
                    standalone::restore_installed(lock)
                }
            })
            .map_err(|e| {
                syslog::reason("switch_failed", e);
                if e == "eARC restoration pending" {
                    e
                } else {
                    "HDMI restoration pending"
                }
            })
    };
    run().map_err(std::io::Error::other)
}
#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;
    #[test]
    fn restore_one_key_after_unrelated_changes_preserves_every_other_setting() {
        for before in [profile::TRIAL, "other_profile"] {
            let db = RefCell::new(
                json!({"configs":{(KEY):before,"keep":123},"usrDefined":[KEY],"other":{"preset":"cinema"}}),
            );
            restore_key(
                "TrueHD",
                || {
                    let v = saved_value(&serde_json::to_vec(&*db.borrow()).unwrap())?;
                    Ok((v.clone(), v))
                },
                |request| {
                    assert_eq!(request, json!({"configs":{"tv.model.edidType":"TrueHD"}}));
                    db.borrow_mut()["configs"][KEY] = request["configs"][KEY].clone();
                    Ok(())
                },
            )
            .unwrap();
            assert_eq!(
                db.into_inner(),
                json!({"configs":{(KEY):"TrueHD","keep":123},"usrDefined":[KEY],"other":{"preset":"cinema"}})
            );
        }
    }
    #[test]
    fn already_original_skips_writes_and_bad_readback_stops_removal() {
        restore_key(
            "TrueHD",
            || Ok(("TrueHD".into(), "TrueHD".into())),
            |_| panic!(),
        )
        .unwrap();
        for (effective, saved) in [("TrueHD", profile::TRIAL), (profile::TRIAL, "TrueHD")] {
            assert!(restore_key(
                "TrueHD",
                || Ok((effective.into(), saved.into())),
                |_| Ok(())
            )
            .is_err());
        }
        for doc in [
            json!({}),
            json!({(KEY):false}),
            json!([{(KEY):"TrueHD"},{(KEY):"conflict"}]),
        ] {
            assert!(saved_value(&serde_json::to_vec(&doc).unwrap()).is_err());
        }
        assert!(restore_key("invalid", || panic!(), |_| panic!()).is_err());
    }
}
