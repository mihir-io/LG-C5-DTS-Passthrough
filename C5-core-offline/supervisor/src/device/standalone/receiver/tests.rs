use super::*;
use serde_json::json;

fn parse(sads: &[&str]) -> Receiver {
    Receiver::parse(&Value::Array(
        sads.iter().map(|h| json!({"hexSAD":h})).collect(),
    ))
    .unwrap()
}

#[test]
fn duplicate_lg_rows_and_variable_flags() {
    let old = parse(&["097f07", "3e1fc0", "5f5401", "5F5401", "675400"]);
    assert!(old.core_48 && old.measured_pair && !old.x_p1_reported);
    assert_eq!(old.ma_rates, Some(0x54));
    for core in ["3D04C0", "3e1fc0", "3f7fff"] {
        for (hd, rates, x) in [
            ("5f4401", 0x44, false),
            ("5F5403", 0x54, true),
            ("5f7e07", 0x54, true),
        ] {
            let a = parse(&["097f07", hd, core, hd]);
            let b = parse(&[core, hd, "097f07"]);
            assert_eq!(a, b);
            assert!(a.core_48 && a.hd_present && !a.measured_pair);
            assert_eq!(a.ma_rates, Some(rates));
            assert_eq!(a.x_p1_reported, x);
        }
    }
}

#[test]
fn do_not_combine_incompatible_partial_capabilities() {
    let partial = parse(&[
        "3d01c0", "3c04c0", "3f04bf", "5f0401", "5f5001", "5e5401", "5f5402", "5f54ff",
    ]);
    assert!(!partial.core_48 && partial.hd_present && partial.ma_rates.is_none());
    let complete = parse(&["5f4401", "5e5401", "5f1001"]);
    assert_eq!(complete.ma_rates, Some(0x44));
    assert!(!complete.core_48);
    for hd in [
        "5f5400", "5f5402", "5f5408", "5f5481", "5e5401", "5f5001", "5f1401",
    ] {
        let r = parse(&["3d04c0", hd]);
        assert!(r.hd_present && r.core_48 && r.ma_rates.is_none());
    }
}

#[test]
fn malformed_descriptors_are_never_ignored() {
    for wrong in [
        "", "00", "3d04c00", "gg04c0", "3d+4c0", "3dé40", "3d80c0", "3d00c0", "bd04c0", "000401",
    ] {
        assert!(Receiver::parse(&json!([{"hexSAD":"3d04c0"},{"hexSAD":wrong}])).is_err());
    }
    for v in [
        Value::Null,
        json!({}),
        json!([{}]),
        json!([{"hexSAD":4}]),
        Value::Array(vec![json!({"hexSAD":"3d04c0"}); 65]),
    ] {
        assert!(Receiver::parse(&v).is_err());
    }
    assert_eq!(parse(&[]), Receiver::default());
}

#[test]
fn independent_core_and_hd_fields() {
    for channels in 1..=8 {
        for rates in 1u8..=127 {
            for detail in [0, 1, 2, 3, 4, 5, 6, 7, 8, 191, 192, 255] {
                let core = format!("{:02x}{rates:02x}{detail:02x}", 0x38 + channels - 1);
                let hd = format!("{:02x}{rates:02x}{detail:02x}", 0x58 + channels - 1);
                let r = parse(&[&core, &hd]);
                assert_eq!(r.core_48, channels >= 6 && rates & 4 != 0 && detail >= 192);
                let qualifies = channels == 8
                    && rates & 4 != 0
                    && rates & 64 != 0
                    && [1, 3, 5, 7].contains(&detail);
                assert_eq!(r.ma_rates.is_some(), qualifies);
                if let Some(advertised) = r.ma_rates {
                    assert!(matches!(advertised, 0x44 | 0x54));
                    assert_eq!(advertised & !rates, 0);
                }
            }
        }
    }
}
