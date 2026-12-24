//! LG can park a decoder with Start=0, Mute=0 and a stale DTS request.
//! A stopped slot identifies the background HDMI viewer to ask webOS to
//! close. It never authorizes removal of the module. The owner continues
//! its normal loop until new independent observations prove release safe.
use super::*;

#[derive(Debug, PartialEq)]
struct Parked {
    port: usize,
    slot: usize,
    request: String,
    output: String,
    peer: [String; 6],
    peer_request: String,
}

fn target(f: &Frame, front: &str, id: u64, requests: [String; 2]) -> Option<Parked> {
    if front != "manager"
        || id == 0
        || f.owner != id
        || f.decoders.len() != 2
        || f.hdmi[0] != "1"
        || !f.output(true)
        || f.outputs.1[4..] != ["PCM", "1", "0", "0"]
        || f.outputs.3[1..] != ["1", "0"]
        || f.outputs.2[4..] != ["1", "0"]
        || !matches!(f.outputs.2[3].as_str(), "PCM" | "Pass-Through")
        || f.decoders.iter().any(|d| d[1] != "0")
    {
        return None;
    }
    // The HDMI receiver can continue to carry data after the TV stops
    // consuming it. Ignore carrier labels here. Use LG's actual binding.
    let slot = match f.decoders.iter().position(|d| d == &CLOSED_SLOT) {
        Some(peer) if requests[peer] == "UNKNOWN" => 1 - peer,
        Some(_) => return None,
        None => cached_slot(f, &requests)?,
    };
    let d = &f.decoders[slot];
    if d[1] != "0"
        || !matches!(requests[slot].as_str(), "DTS" | "DTS_HD" | "PCM")
        || !matches!(d[2].as_str(), "0" | "1")
        || d[3] != "UNKNOWN"
        || !matches!(d[4].as_str(), "0" | "2")
        || d[5] != "1"
    {
        return None;
    }
    let port = (1..=4).find(|&p| driver_index(p).is_ok_and(|i| d[0] == format!("HDMI_PORT{i}")))?;
    Some(Parked {
        port,
        slot,
        request: requests[slot].clone(),
        output: f.outputs.2[3].clone(),
        peer: f.decoders[1 - slot].clone(),
        peer_request: requests[1 - slot].clone(),
    })
}

pub(super) fn is_pending(id: u64) -> bool {
    snapshot(id).is_ok()
}

fn snapshot(id: u64) -> Result<Parked> {
    let front = foreground()?;
    check(front == "manager", "not in manager")?;
    let f = Frame::read(1)?;
    let a = text("/proc/lgtv-driver/audio/adec.p0")?;
    let b = text("/proc/lgtv-driver/audio/adec.p1")?;
    target(&f, &front, id, checked_requests(&f, [&a, &b])?).ok_or("no parked HDMI viewer")
}

fn process(list: &Value, name: &str) -> Option<u32> {
    let all = list["running"].as_array()?;
    if !all.iter().all(|entry| entry["id"].is_string()) {
        return None;
    }
    let mut candidates = all.iter().filter(|item| item["id"] == name);
    let pid = candidates.next()?["processid"]
        .as_str()?
        .parse::<u32>()
        .ok()?;
    (pid > 1 && candidates.next().is_none()).then_some(pid)
}

pub(super) fn request_close(id: u64) -> Result<()> {
    active()?;
    let candidate = snapshot(id)?;
    let name = format!("com.webos.app.hdmi{}", candidate.port);
    let viewer = || process(&luna("running", json!({}))?, &name).ok_or("no unique cached viewer");
    let pid = viewer()?;
    let evidence = counters()?;
    check(
        snapshot(id)? == candidate
            && viewer()? == pid
            && counters()? == evidence
            && number("/sys/module/aud/parameters/aud_dsp_reset_count")? == 0
            && owner()? == id
            && foreground()? == "manager",
        "HDMI viewer changed",
    )?;
    active()?;
    luna("close-input", json!({"id":name}))?;
    crate::device::launcher::syslog::detail(
        "viewer_close",
        format_args!(
            "port={} slot={} peer_open={}",
            candidate.port, candidate.slot, candidate.peer[5]
        ),
    );
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selects_only_the_stopped_background_viewer_and_never_approves_release() {
        let (mut f, mut rows) = super::super::tests::one_closed();
        f.decoders[1][2] = "0".into();
        rows[1] = rows[1]
            .replace("Mute=1", "Mute=0")
            .replace("UserCodec=PCM", "UserCodec=DTS_HD");
        for (input, output) in [
            (
                ["1", "1", "DTS_HD", "192000", "23296", "281250"],
                "Pass-Through",
            ),
            (["1", "0", "NO_AUDIO", "768000", "23296", "140625"], "PCM"),
            (
                ["1", "1", "DEFAULT", "768000", "23296", "140625"],
                "Pass-Through",
            ),
            (["1", "1", "PCM", "48000", "6144", "140625"], "PCM"),
        ] {
            f.hdmi = input.map(str::to_owned);
            f.outputs.2[3] = output.into();
            let requests = checked_requests(&f, [&rows[0], &rows[1]]).unwrap();
            let select =
                |frame: &Frame, front: &str, id| target(frame, front, id, requests.clone());
            let candidate = select(&f, "manager", 37).unwrap();
            assert_eq!((candidate.port, candidate.slot), (1, 1));
            assert!(!disconnected(&f, "manager", true, 37));
            assert!(drained_slot(&f, "manager", true, 37).is_none());
            for front in ["home", "1", "3", "unknown", ""] {
                assert!(select(&f, front, 37).is_none());
            }
            for id in [0, 36, 38] {
                assert!(select(&f, "manager", id).is_none());
            }
            for (index, field, value) in [
                (1, 1, "1"),
                (0, 1, "1"),
                (0, 5, "1"),
                (1, 3, "DTS_HD"),
                (1, 0, "HDMI_PORT4"),
                (1, 0, "UNKNOWN"),
                (1, 4, "6"),
                (1, 5, "0"),
            ] {
                let mut bad = f.clone();
                bad.decoders[index][field] = value.into();
                assert!(select(&bad, "manager", 37).is_none());
            }
            let mut playing = f.clone();
            playing.outputs.2[5] = "2".into();
            assert!(select(&playing, "manager", 37).is_none());
            let mut reverse = f.clone();
            reverse.decoders.swap(0, 1);
            for port in 1..=4 {
                reverse.decoders[0][0] = format!("HDMI_PORT{}", 4 - port);
                let picked =
                    target(&reverse, "manager", 37, ["DTS".into(), "UNKNOWN".into()]).unwrap();
                assert_eq!((picked.port, picked.slot), (port, 0));
            }
        }
    }
    #[test]
    fn two_stopped_viewers_identify_the_single_unmuted_binding() {
        let (mut f, _) = super::super::tests::one_closed();
        f.decoders[0] = ["HDMI_PORT1", "0", "1", "UNKNOWN", "2", "1"].map(String::from);
        f.decoders[1][2] = "0".into();
        let select = |f: &Frame| target(f, "manager", 37, ["PCM".into(), "DTS".into()]);
        assert_eq!(select(&f).unwrap().port, 1);
        for (i, k, v) in [
            (0, 0, "HDMI_PORT3"),
            (0, 2, "0"),
            (1, 2, "1"),
            (0, 1, "1"),
            (1, 1, "1"),
            (0, 3, "PCM"),
            (1, 5, "0"),
        ] {
            let mut bad = f.clone();
            bad.decoders[i][k] = v.into();
            assert!(select(&bad).is_none());
        }
    }
    #[test]
    fn requires_unique_background_process() {
        let name = "com.webos.app.hdmi1";
        let app = json!({"id":name,"processid":"901"});
        assert_eq!(process(&json!({"running":[app]}), name), Some(901));
        for list in [
            json!([]),
            json!([app, app]),
            json!([{"id":name,"processid":"1"}]),
            json!([{"id":name}]),
            json!([{"id":"other","processid":"901"}]),
        ] {
            assert_eq!(process(&json!({"running":list}), name), None);
        }
    }
}
