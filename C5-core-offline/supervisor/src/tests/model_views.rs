//! Offline design check. No file I/O or registration with LG's configuration service.
//! An HDMI-only read projection lets LG remain the sole writer of the stock object.
mod recovery;

use serde_json::{json, Value};

const KEY: &str = "/tv.model/edidType";
const REGISTER: &str = "/com.webos.service.config/usrDefined";
const STOCK: &str = "TrueHD";
const TRIAL: &str = "TrueHD+dts";

fn stock() -> Value {
    json!({
        "com.webos.service.config":{"usrDefined":["tv.model.edidType","tv.model.other","group.remove"]},
        "tv.model":{"edidType":STOCK,"other":1},
        "group":{"remove":true}
    })
}

fn known_model(doc: &Value, expected: &str) -> bool {
    let Some(fields) = doc.pointer(REGISTER).and_then(Value::as_array) else {
        return false;
    };
    doc.pointer(KEY).and_then(Value::as_str) == Some(expected)
        && fields.iter().all(Value::is_string)
        && fields.iter().filter(|k| *k == "tv.model.edidType").count() == 1
}

fn hdmi_view(canonical: &Value, ready: bool) -> Value {
    let mut view = canonical.clone();
    if ready && known_model(canonical, STOCK) {
        *view.pointer_mut(KEY).unwrap() = json!(TRIAL);
    }
    view
}

// Alternative for comparing two full objects only. Equality is insufficient
// for concurrency on disk. This assumes one writer holds the entire transaction.
fn split_proposal(baseline: &Value, current: &Value, mut proposed: Value) -> Option<Value> {
    if baseline != current || !known_model(baseline, STOCK) || !known_model(&proposed, TRIAL) {
        return None;
    }
    *proposed.pointer_mut(KEY)? = baseline.pointer(KEY)?.clone();
    Some(proposed)
}

#[test]
fn preserve_siblings_additions_and_deletions_across_restart() {
    let original = stock();
    let mut proposed = hdmi_view(&original, true);
    proposed["tv.model"]["other"] = json!(2);
    proposed["new"] = json!({"key":[null, "text", 27]});
    *proposed.pointer_mut(REGISTER).unwrap() =
        json!(["new.key", "tv.model.other", "tv.model.edidType"]);
    proposed.as_object_mut().unwrap().remove("group");
    let canonical = split_proposal(&original, &original, proposed.clone()).unwrap();
    assert_eq!(
        canonical,
        json!({
            "com.webos.service.config":{"usrDefined":["new.key","tv.model.other","tv.model.edidType"]},
            "tv.model":{"edidType":STOCK,"other":2},
            "new":{"key":[null,"text",27]}
        })
    );
    assert_eq!(hdmi_view(&canonical, true), proposed);
    assert_eq!(hdmi_view(&canonical, false), canonical);
    let reopened: Value = serde_json::from_slice(&serde_json::to_vec(&canonical).unwrap()).unwrap();
    assert_eq!(reopened, canonical);
    assert_eq!(hdmi_view(&reopened, true), proposed);
}

#[test]
fn reject_stale_or_conflicting_full_documents() {
    let original = stock();
    let mut latest = original.clone();
    latest["tv.model"]["concurrent"] = json!(true);
    let proposed = hdmi_view(&original, true);
    assert!(split_proposal(&original, &latest, proposed).is_none());
    assert_eq!(hdmi_view(&latest, true)["tv.model"]["concurrent"], true);

    for new_list in [
        json!([]),
        json!(["tv.model.edidType", "tv.model.edidType"]),
        json!([false, "tv.model.edidType"]),
    ] {
        let mut invalid = hdmi_view(&original, true);
        *invalid.pointer_mut(REGISTER).unwrap() = new_list;
        assert!(split_proposal(&original, &original, invalid).is_none());
    }
    let mut different_model = original.clone();
    *different_model.pointer_mut(KEY).unwrap() = json!("future");
    assert_eq!(hdmi_view(&different_model, true), different_model);
    assert!(split_proposal(&original, &original, different_model).is_none());

    for conflict in [
        json!({}),
        json!({"tv.model":null}),
        json!({"tv.model":{"edidType":false}}),
        json!({"tv.model":{"edidType":"future"}}),
    ] {
        assert_eq!(hdmi_view(&conflict, true), conflict);
        assert!(split_proposal(&original, &original, conflict.clone()).is_none());
        assert!(split_proposal(&conflict, &conflict, hdmi_view(&original, true)).is_none());
    }
}

#[test]
fn an_hdmi_read_never_changes_the_canonical_object() {
    let mut canonical = stock();
    for i in 0..100 {
        canonical["tv.model"]["other"] = json!(i);
        let view = hdmi_view(&canonical, true);
        assert_eq!(view["tv.model"]["edidType"], TRIAL);
        assert_eq!(view["tv.model"]["other"], i);
        assert_eq!(canonical["tv.model"]["edidType"], STOCK);
        assert_eq!(hdmi_view(&canonical, false), canonical);
        assert_eq!(
            split_proposal(&canonical, &canonical, view).unwrap(),
            canonical
        );
    }
}
