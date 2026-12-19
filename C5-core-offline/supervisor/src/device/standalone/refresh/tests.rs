use super::*;

const STOCK: &str = profile::EARLY;
const DTS: &str = "320f7f071507505706003d1ec05f7e07675400";

fn trial(
    p: usize,
    sink: usize,
    b: &[u8],
    before: &str,
    enable: bool,
    change: &str,
) -> Result<Option<Action>> {
    let mut menu =
        json!({"soundOutput":"external_arc","soundOutputDigital":"passThrough","eArcSupport":"on"});
    menu[format!("inputAudioFormatHDMI{p}")] = json!("bitstream");
    let mut state = json!({"audioDeviceType":"arc","arcActivation":"eARC","advancedEarcCapability":[{"hexSAD":"3e1fc0"},{"hexSAD":"5f5401"}]});
    let mut info = json!({"eARC":true,"arcHDMIPort":sink,"edidInfo":[{"port":p,"dynamicEdid":true,"SADs":before,"SADB":"835f0000"}]});
    let mut controls = json!({"data":[{"inputType":"hdmi","ctrlType":2,"inputPort":p,"sads":before,"sadb":"835f0000"}]});
    let mut links = [1; 4];
    match change {
        "unplugged" => links[p - 1] = 0,
        "pcm" => menu[format!("inputAudioFormatHDMI{p}")] = json!("pcm"),
        "arc" => state["arcActivation"] = json!("ARC"),
        "receiver" => state["advancedEarcCapability"][1]["hexSAD"] = json!("5f4401"),
        "off" => menu["eArcSupport"] = json!("off"),
        "optical" => menu["soundOutput"] = json!("external_optical"),
        "non_dynamic" => info["edidInfo"][0]["dynamicEdid"] = json!(false),
        "invalid" => controls["data"][0]["sadb"] = json!("83000000"),
        "duplicate" => controls["data"] = json!([{"inputPort":p},{"inputPort":p}]),
        _ => (),
    }
    let route = output(&state, &info, &menu, &links)?;
    let input = Inputs {
        menu: &menu,
        controls: &controls,
        info: &info,
        links,
        route: &route,
    };
    plan(&input, p, b, enable)
}

#[test]
fn reversible_edid_for_every_source_and_return_port() {
    for port in 1..=4 {
        for off in [128, 256] {
            let orig = edid::fixture(port, off, STOCK);
            let full = edid::fixture(port, off, DTS);
            for sink in 1..=4 {
                for cached in [STOCK, DTS] {
                    let on = trial(port, sink, &orig, cached, true, "").unwrap();
                    let back = trial(port, sink, &full, cached, false, "").unwrap();
                    if port == sink {
                        assert!(on.is_none() && back.is_none());
                        continue;
                    }
                    let a = on.unwrap();
                    let b = back.unwrap();
                    assert_eq!(a.edit.after, sha(&full));
                    assert_eq!(b.edit.after, sha(&orig));
                    assert_eq!(a.port, port);
                    assert_eq!(a.sink, sink);
                    assert!(trial(port, sink, &orig, cached, false, "")
                        .unwrap()
                        .is_none());
                    assert!(trial(port, sink, &full, cached, true, "")
                        .unwrap()
                        .is_none());
                }
            }
        }
    }
}

#[test]
fn no_publication_on_wrong_route_or_unrecognized_profile() {
    for (value, enable) in [(DTS, false), (STOCK, true)] {
        let mut b = edid::fixture(1, 128, value);
        for change in [
            "unplugged",
            "pcm",
            "arc",
            "receiver",
            "off",
            "optical",
            "non_dynamic",
        ] {
            assert!(trial(1, 2, &b, value, enable, change).unwrap().is_none());
        }
        for change in ["duplicate", "invalid"] {
            assert!(trial(1, 2, &b, value, enable, change).is_err());
        }
        assert!(trial(1, 2, &b, "foreign", enable, "").is_err());
        assert!(trial(4, 2, &b, value, enable, "").is_err());
        b[159] ^= 1;
        assert!(trial(1, 2, &b, value, enable, "").is_err());
    }
}
