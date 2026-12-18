//! Test-only contract for the future local app. No device calls or writes.
//! A trusted backend must establish ownership, stop automatic reapplication,
//! retire driver overrides and serialize operations before requesting a plan.
use super::{hdmi_view, json, known_model, stock, Value, KEY, REGISTER, STOCK, TRIAL};

#[derive(Debug, Clone, PartialEq)]
enum Plan {
    AlreadyStock,
    SetOneKey(Value),
    Stop,
}

fn plan(owned_and_quiescent: bool, current: &Value, effective: Option<&str>) -> Plan {
    if effective == Some(STOCK) && known_model(current, STOCK) {
        return Plan::AlreadyStock;
    }
    if owned_and_quiescent && effective == Some(TRIAL) && known_model(current, TRIAL) {
        return Plan::SetOneKey(json!({"configs":{"tv.model.edidType":STOCK}}));
    }
    Plan::Stop
}

// Compare against the immediately preceding read. A mismatch requires a
// fresh inspection. Never repair it by copying a historical backup over LG.
fn verified(before: &Value, after: &Value, effective: Option<&str>) -> bool {
    if !known_model(before, TRIAL) || !known_model(after, STOCK) || effective != Some(STOCK) {
        return false;
    }
    let mut expected = before.clone();
    *expected.pointer_mut(KEY).unwrap() = json!(STOCK);
    after == &expected
}

#[test]
fn disable_preserves_later_preferences_and_is_idempotent() {
    let mut latest = stock();
    latest["tv.model"]["other"] = json!(42);
    latest["another"] = json!({"field": {"enabled":true}});
    latest
        .pointer_mut(REGISTER)
        .unwrap()
        .as_array_mut()
        .unwrap()
        .push(json!("another.field"));
    let before = hdmi_view(&latest, true);
    let request = plan(true, &before, Some(TRIAL));
    assert_eq!(
        request,
        Plan::SetOneKey(json!({"configs":{"tv.model.edidType":"TrueHD"}}))
    );
    assert!(verified(&before, &latest, Some(STOCK)));
    assert_eq!(plan(true, &latest, Some(STOCK)), Plan::AlreadyStock);
}

#[test]
fn do_not_trust_api_success_or_disk_alone() {
    let restored = stock();
    let before = hdmi_view(&restored, true);
    assert!(!verified(&before, &before, Some(STOCK)));
    assert!(!verified(&before, &restored, Some(TRIAL)));
    assert!(!verified(&before, &restored, None));
    let mut unexpected = restored.clone();
    unexpected["tv.model"]["other"] = json!(31);
    assert!(!verified(&before, &unexpected, Some(STOCK)));
    assert_eq!(plan(true, &before, Some(STOCK)), Plan::Stop);
    assert_eq!(plan(true, &restored, Some(TRIAL)), Plan::Stop);
}

#[test]
fn cannot_repair_an_unreachable_service_or_assume_ownership() {
    let before = hdmi_view(&stock(), true);
    assert_eq!(plan(false, &before, Some(TRIAL)), Plan::Stop);
    assert_eq!(plan(true, &before, None), Plan::Stop);
    assert_eq!(plan(true, &before, Some("future")), Plan::Stop);
    for doc in [
        Value::Null,
        json!({"tv.model":{"edidType":TRIAL}}),
        json!({"com.webos.service.config":{"usrDefined":["tv.model.edidType"]}}),
    ] {
        assert_eq!(plan(true, &doc, Some(TRIAL)), Plan::Stop);
    }
}

// Offline decision table for a fresh service launch. A surviving process
// waking from standby is not a new launch. The "armed" record would be kept
// through playback and cleared only after verified clean shutdown or disable.
#[derive(Debug, Clone, Copy, PartialEq)]
enum Checkpoint {
    Clean,
    Armed,
    Hold,
}

#[derive(Debug, PartialEq)]
enum Decision {
    KeepOff,
    ArmAndKeep,
    ArmThenEnable,
    Disable(Plan),
    Hold(Plan),
}

fn startup(
    wanted: bool,
    previous: Checkpoint,
    reported_crash: bool,
    early_recovery_proven: bool,
    observed: Plan,
) -> Decision {
    // Save Hold before any recovery request. Neither an interrupted restore
    // nor the original user preference may silently re-enable the override.
    if reported_crash || previous != Checkpoint::Clean || observed == Plan::Stop {
        return Decision::Hold(observed);
    }
    if !wanted {
        return match observed {
            Plan::AlreadyStock => Decision::KeepOff,
            other => Decision::Disable(other),
        };
    }
    if !early_recovery_proven {
        return Decision::Hold(observed);
    }
    match observed {
        Plan::AlreadyStock => Decision::ArmThenEnable,
        Plan::SetOneKey(_) => Decision::ArmAndKeep,
        Plan::Stop => unreachable!(),
    }
}

#[test]
fn clean_launch_avoids_repeated_config_writes() {
    let current = hdmi_view(&stock(), true);
    let enabled = || plan(true, &current, Some(TRIAL));
    let choose = |want, state| startup(want, Checkpoint::Clean, false, true, state);
    assert_eq!(choose(true, enabled()), Decision::ArmAndKeep);
    assert_eq!(choose(true, Plan::AlreadyStock), Decision::ArmThenEnable);
    assert_eq!(choose(false, enabled()), Decision::Disable(enabled()));
    assert_eq!(choose(false, Plan::AlreadyStock), Decision::KeepOff);
    assert_eq!(
        startup(true, Checkpoint::Clean, false, false, Plan::AlreadyStock),
        Decision::Hold(Plan::AlreadyStock)
    );
}

#[test]
fn crash_or_power_loss_wins_over_enable_and_latches_off() {
    let current = hdmi_view(&stock(), true);
    let enabled = || plan(true, &current, Some(TRIAL));
    for (previous, crash) in [
        (Checkpoint::Clean, true),
        (Checkpoint::Armed, false),
        (Checkpoint::Hold, false),
    ] {
        for wanted in [true, false] {
            for proven in [true, false] {
                for observed in [Plan::Stop, Plan::AlreadyStock, enabled()] {
                    let expected = observed.clone();
                    assert_eq!(
                        startup(wanted, previous, crash, proven, observed),
                        Decision::Hold(expected)
                    );
                }
            }
        }
    }
    // Simulate losing power after one write but before confirmation.
    let mixed = plan(true, &current, Some(STOCK));
    assert_eq!(
        startup(true, Checkpoint::Hold, false, true, mixed),
        Decision::Hold(Plan::Stop)
    );
    assert_eq!(
        startup(
            true,
            Checkpoint::Hold,
            false,
            true,
            plan(true, &stock(), Some(STOCK))
        ),
        Decision::Hold(Plan::AlreadyStock)
    );
}
