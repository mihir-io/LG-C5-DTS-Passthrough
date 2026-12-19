use super::*;

fn setup() -> (Value, Value, Value) {
    (
        json!({"audioDeviceType":"arc","arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]}),
        json!({"arcHDMIPort":2,"eARC":true}),
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"}),
    )
}

#[test]
fn changes_disarm_hd_before_the_next_proposal() {
    let (mut s, a, mut m) = setup();
    assert!(output(&s, &a, &m, &[1; 4]).unwrap().hd);
    for i in 0..8 {
        m["soundOutput"] = json!("external_optical");
        let o = output(&s, &a, &m, &[1; 4]).unwrap();
        assert!(o.core && !o.hd && o.sink.is_none() && !o.confirmed);
        m["soundOutput"] = json!("external_arc");
        s["arcActivation"] = json!("ARC");
        let o = output(&s, &a, &m, &[1; 4]).unwrap();
        assert!(o.core && !o.hd && !o.confirmed);
        assert!(o.receiver.core_48 && o.receiver.hd_present);
        s["arcActivation"] = json!("eARC");
        assert!(output(&s, &a, &m, &[1; 4]).unwrap().hd, "cycle {i}");
    }
    m["soundOutputDigital"] = json!("auto");
    assert!(!output(&s, &a, &m, &[1; 4]).unwrap().core);
}
#[test]
fn stale_caps_and_missing_sinks() {
    let (mut s, a, mut m) = setup();
    assert!(!output(&s, &a, &m, &[1, 0, 1, 1]).unwrap().core);
    m["eArcSupport"] = json!("off");
    assert!(!output(&s, &a, &m, &[1; 4]).unwrap().core);
    m["eArcSupport"] = json!("on");
    s["advancedEarcCapability"] = json!([{"hexSAD":"150750"}]);
    assert!(!output(&s, &a, &m, &[1; 4]).unwrap().core);
    s["arcActivation"] = json!("ARC");
    let o = output(&s, &a, &m, &[1; 4]).unwrap();
    assert!(o.core && !o.hd && !o.confirmed);
    s["advancedEarcCapability"] = json!([{"hexSAD":"3e1"}]);
    assert!(output(&s, &a, &m, &[1; 4]).is_err());
    for other in ["tv_speaker", "bt_soundbar", "", "unknown"] {
        m["soundOutput"] = json!(other);
        assert_eq!(output(&s, &a, &m, &[1; 4]).unwrap().route, Route::Suspend);
    }
}
#[test]
fn port_roles_are_discovered() {
    let (s, mut a, m) = setup();
    for p in 1..=4 {
        a["arcHDMIPort"] = json!(p);
        let route = output(&s, &a, &m, &[1; 4]).unwrap();
        let inputs = Inputs {
            menu: &m,
            info: &a,
            controls: &Value::Null,
            links: [1; 4],
            route: &route,
        };
        assert_eq!(inputs.port(p, &[]).unwrap().role, "return_channel");
        assert_eq!(inputs.port(p % 4 + 1, &[]).unwrap().role, "pcm_or_unknown");
    }
}
#[test]
fn wait_for_slow_sources_discard_stale_samples() {
    let mut t = Tracker::<u8>::default();
    for _ in 0..86400 {
        assert!(t.invalidate() <= 30000);
    }
    let at = 90_000_000_000;
    assert!(!t.see(at, 4));
    assert!(!t.see(at + 500_000, 4));
    assert!(t.see(at + 620_000, 4));
    assert_eq!(t.epoch, 1);
    assert!(!t.see(at + 710_000, 1));
    assert!(!t.see(at + 725_000, 4));
    assert!(!t.see(at + 62_000_000, 4));
    assert!(!t.see(at + 61_000_000, 4));
    assert_eq!(t.invalidate(), 1000);
    assert!(!t.see(at + 63_000_000, 4));
    assert!(t.see(at + 64_000_000, 4));
    assert_eq!(t.epoch, 6);
}
