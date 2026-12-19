//! Offline comparison for withdrawing a previously observed DTS offer.
//! A digest can establish byte identity, never who made the change. No
//! output of this module is a service request or a replacement EDID.
use super::*;

#[derive(serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Case {
    port: usize,
    original: String,
    current: String,
    hd: bool,
    // Full EDID digest from readback after publication, not the proposal.
    published: Option<String>,
    same_context: bool,
}

#[derive(Debug, PartialEq, Eq, serde::Serialize)]
#[serde(tag = "outcome", rename_all = "snake_case")]
enum Outcome {
    Original,
    OriginalAudio,
    ExactCandidate { predicted: String },
    ChangedLayoutReview { predicted: String },
    Conflict { reason: &'static str },
}

fn compare(c: &Case) -> Result<Outcome> {
    let original = decode(&c.original)?;
    let current = decode(&c.current)?;
    check(
        advertised(c.port, &original)? == Advertised::NoDts,
        "baseline already advertises DTS",
    )?;
    if current == original {
        return Ok(Outcome::Original);
    }
    let live = parse(&current, c.port)?;
    let before = parse(&original, c.port)?;
    let block = |l: &Layout| (l.extension + l.start)..(l.extension + l.end);
    let audio = &current[block(&live)];
    let stock = &original[block(&before)];
    let items = descriptors(audio)?;
    check(before.speaker == live.speaker, "changed speaker block")?;
    if audio == stock {
        return Ok(Outcome::OriginalAudio);
    }

    check(c.same_context, "changed connection or session")?;
    let offer = if c.hd {
        limited_offer(items).unwrap_or(Offer::Hd)
    } else {
        Offer::Core
    };
    let edit = plan(c.port, &original, offer)?;
    check(
        c.published.as_ref() == Some(&edit.after),
        "missing or mismatched publication",
    )?;
    check(hex(audio) == edit.target, "different audio block")?;

    // Reconstruct from today's timing and video blocks. Applying the
    // forward edit must reproduce the entire current image byte for byte.
    let restored = replace(&current, &live, stock)?;
    let back = parse(&restored, c.port)?;
    check(
        &restored[block(&back)] == stock && replace(&restored, &back, audio)? == current,
        "restoration round trip",
    )?;
    let predicted = sha(&restored);
    if sha(&current) == edit.after {
        check(restored == original, "unexpected original image")?;
        Ok(Outcome::ExactCandidate { predicted })
    } else {
        // Review only. A different EDID with identical audio could belong
        // to a different device or LG generation, even on the same socket.
        Ok(Outcome::ChangedLayoutReview { predicted })
    }
}

pub(in crate::device) fn replay() -> Result<()> {
    let results = cases::<Case>()?
        .iter()
        .map(|c| {
            let outcome = compare(c).unwrap_or_else(|reason| Outcome::Conflict { reason });
            json!({"port":c.port,"result":outcome})
        })
        .collect::<Vec<_>>();
    report(&json!(results))
}

#[cfg(test)]
mod tests {
    use super::*;
    const STOCK: &str = "2c0f7f07150750570600675400";
    fn case(n: usize, hd: bool) -> Case {
        let original = fixture(n, 128, STOCK);
        let edit = plan(n, &original, if hd { Offer::Hd } else { Offer::Core }).unwrap();
        Case {
            port: n,
            original: hex(&original),
            current: hex(&fixture(n, 128, &edit.target)),
            hd,
            published: Some(edit.after),
            same_context: true,
        }
    }

    #[test]
    fn checked_restore_all_ports_and_both_formats() {
        for n in 1..=4 {
            for hd in [false, true] {
                let mut c = case(n, hd);
                assert_eq!(
                    compare(&c),
                    Ok(Outcome::ExactCandidate {
                        predicted: sha(&fixture(n, 128, STOCK))
                    })
                );
                c.current = c.original.clone();
                c.published = None;
                c.same_context = false;
                assert_eq!(compare(&c), Ok(Outcome::Original));
            }
        }
    }

    #[test]
    fn limited_hd_requires_its_own_published_digest() {
        for n in 1..=4 {
            for rates in [0x44, 0x54] {
                let mut c = case(n, true);
                let original = decode(&c.original).unwrap();
                let (edit, image) = build(n, &original, Offer::LimitedHd(rates)).unwrap();
                c.current = hex(&image);
                assert_eq!(compare(&c), Err("missing or mismatched publication"));
                c.published = Some(edit.after);
                assert_eq!(
                    compare(&c),
                    Ok(Outcome::ExactCandidate {
                        predicted: sha(&original)
                    })
                );
                c.hd = false;
                assert!(compare(&c).is_err());
                c.hd = true;
                c.same_context = false;
                assert!(compare(&c).is_err());
            }
        }
    }

    #[test]
    fn changed_video_layout_is_review_only_and_preserves_current_timings() {
        let mut c = case(3, true);
        let edit = plan(3, &decode(&c.original).unwrap(), Offer::Hd).unwrap();
        c.current = hex(&fixture(3, 256, &edit.target));
        assert_eq!(
            compare(&c),
            Ok(Outcome::ChangedLayoutReview {
                predicted: sha(&fixture(3, 256, STOCK))
            })
        );
        c.current = hex(&fixture(3, 256, STOCK));
        assert_eq!(compare(&c), Ok(Outcome::OriginalAudio));
    }

    #[test]
    fn lost_ownership_and_unrelated_changes_refuse_reconstruction() {
        let mut c = case(4, true);
        c.same_context = false;
        assert!(compare(&c).is_err());
        c.same_context = true;
        c.published = None;
        assert!(compare(&c).is_err());
        c.published = case(1, true).published;
        assert!(compare(&c).is_err());
        let mut c = case(3, true);
        c.current = case(3, false).current;
        assert_eq!(compare(&c), Err("different audio block"));
        c.current = case(2, true).current;
        assert!(compare(&c).is_err());
        c.original = case(3, true).current;
        assert_eq!(compare(&c), Err("baseline already advertises DTS"));
    }

    #[test]
    fn changed_speaker_block_and_damaged_checksum_are_conflicts() {
        let mut c = case(1, false);
        let mut image = decode(&c.current).unwrap();
        image[139] ^= 1;
        c.current = hex(&image);
        assert_eq!(compare(&c), Err("EDID checksum"));
        image[255] = sum(&image[128..255]).wrapping_neg();
        c.current = hex(&image);
        assert_eq!(compare(&c), Err("changed speaker block"));
    }
}
