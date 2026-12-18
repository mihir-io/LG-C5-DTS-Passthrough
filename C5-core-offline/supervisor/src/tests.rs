use super::*;
use serde_json::json;
fn event(s: &mut Option<Session>, at: u64, op: &str, data: Decision) -> Result<Decision> {
    let mut i = json!({"op":op,"at":at,"owner":99});
    i.as_object_mut()
        .unwrap()
        .extend(data.as_object().unwrap().clone());
    dispatch(s, serde_json::from_value(i).unwrap())
}
fn start(mode: &str) -> Option<Session> {
    let mut s = None;
    event(&mut s, 1, "open", json!({"mode":mode,"window":1})).unwrap();
    s
}
fn plan(s: &mut Option<Session>, at: u64, kind: &str, block: &str) -> Result<Decision> {
    event(
        s,
        at,
        "repair",
        json!({"current":1,"check":{"kind":kind,"start":2,"count":1,
 "profile":block,"port":"3","pins":[1,1],"menu":["external_arc","passThrough","on"],
 "optical":["0","0","0","1"],"output":["1","1","0"],"earc":"On","measured":at}}),
    )
}
const STOCK: &str = "2f3ae2a131c72dcc0f1417739d21b098e60119a0581c94ee9cdc20258cdad5f6";
const TRIAL: &str = "c150d2a9f3783fa9788ba8337c8c2b65b1b5b4c8c6d5c0bb288709cbbbddfb20";
#[test]
fn repair_once_and_require_readback() {
    let mut s = start("earc");
    for (at, hash, action) in [
        (2, STOCK, "observe"),
        (2_000_000, STOCK, "publish"),
        (3_000_000, STOCK, "observe"),
        (3_400_000, TRIAL, "observe"),
        (5_200_000, TRIAL, "rejoin"),
    ] {
        assert_eq!(plan(&mut s, at, "speaker", hash).unwrap()["action"], action);
    }
    assert!(plan(&mut s, 6_000_000, "speaker", STOCK).is_err());
}
#[test]
fn regenerated_is_read_only() {
    let mut s = start("earc");
    assert_eq!(plan(&mut s, 2, "orei", TRIAL).unwrap()["action"], "observe");
    assert_eq!(
        plan(&mut s, 700_000, "orei", TRIAL).unwrap()["action"],
        "rejoin"
    );
}
#[test]
fn never_publish_on_rapid_toggle() {
    let mut s = start("earc");
    plan(&mut s, 2, "earc", STOCK).unwrap();
    assert!(plan(&mut s, 2_000_000, "earc", STOCK).is_err());
}
#[test]
fn arc_does_not_accept_earc_actions() {
    let mut s = start("arc");
    assert!(plan(&mut s, 2, "active", TRIAL).is_err());
    assert!(event(&mut s, 3, "close", json!({})).is_err());
}
#[test]
fn stale_or_replaced_owner() {
    let mut s = start("earc");
    let mut msg: Input = serde_json::from_value(json!({"op":"close","at":2,"owner":100})).unwrap();
    assert!(dispatch(&mut s, msg).is_err());
    msg = serde_json::from_value(json!({"op":"close","at":0,"owner":99})).unwrap();
    assert!(dispatch(&mut s, msg).is_err());
}
#[test]
fn menu_deadline_is_exclusive() {
    for (now, retried, ok) in [
        (4_000_000, false, true),
        (4_000_001, false, false),
        (4_499_999, true, true),
        (4_500_000, true, false),
    ] {
        let mut s = start("earc");
        assert_eq!(
            event(
                &mut s,
                now,
                "menu",
                json!({"since":1,"issued":500_000,"reply":900_000,"retried":retried})
            )
            .is_ok(),
            ok
        )
    }
}
#[test]
fn valid_message_shape_only() {
    for op in ["unknown", "repair", "open", "verify"] {
        assert!(serde_json::from_value::<Input>(
            json!({"op":op,"at":42,"owner":123,"command":"bad"})
        )
        .is_err())
    }
}
