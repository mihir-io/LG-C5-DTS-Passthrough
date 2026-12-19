use super::*;
pub(in crate::device) fn fixture(port: usize, off: usize, sound: &str) -> Vec<u8> {
    let mut b = vec![0u8; if off == 128 { 256 } else { 512 }];
    b[1..7].fill(255);
    b[126] = (b.len() / 128 - 1) as u8;
    b[127] = sum(&b[..127]).wrapping_neg();
    let t = &mut b[off..off + 128];
    let block = decode(sound).unwrap();
    let start = 14 + block.len();
    t[..10].copy_from_slice(&[2, 3, start as u8, 1, 0x65, 3, 12, 0, (port as u8) << 4, 0]);
    t[10..14].copy_from_slice(&[0x83, 0x5f, 0, 0]);
    t[14..start].copy_from_slice(&block);
    t[start..start + 18].fill(0x26);
    t[127] = sum(&t[..127]).wrapping_neg();
    b
}
const STOCK: &str = "2c0f7f07150750570600675400";
const FULL: &str = "320f7f071507505706003d1ec05f7e07675400";
#[test]
fn lg_order_is_preserved_only_with_exact_compatible_descriptors() {
    for n in 1..=4 {
        for full in [
            FULL,
            "320957071507505707013d1ec05f7e07670407",
            "320f7f071507505706006754005f7e073d1ec0",
        ] {
            let b = fixture(n, 128, full);
            let keep = plan(n, &b, Offer::Hd).unwrap();
            assert!(keep.unchanged());
            assert_eq!(keep.target, full);
            let narrow = plan(n, &b, Offer::Core).unwrap();
            assert!(!narrow.unchanged());
            assert!(narrow.target.contains("3d04c0") && !narrow.target.contains("5f7e07"));
            let core = fixture(n, 128, &narrow.target);
            assert!(plan(n, &core, Offer::Core).unwrap().unchanged());
        }
        let wrong = fixture(n, 128, &FULL.replace("5f7e07", "5f5401"));
        assert!(!plan(n, &wrong, Offer::Hd).unwrap().unchanged());
    }
}
#[test]
fn base_timing_and_empty_cta_tail() {
    let mut x = fixture(3, 256, STOCK);
    let i = 256 + x[258] as usize;
    x[i..383].fill(0);
    x[383] = sum(&x[256..383]).wrapping_neg();
    assert!(parse(&x, 3).is_err());
    x[54..72].fill(0x32);
    x[127] = sum(&x[..127]).wrapping_neg();
    assert_eq!(plan(3, &x, Offer::Hd).unwrap().target, FULL);
}
#[test]
fn all_ports_round_trip_including_detailed_timing() {
    for p in 1..=4 {
        for offset in [128, 256] {
            let x = fixture(p, offset, STOCK);
            let e = plan(p, &x, Offer::Hd).unwrap();
            assert_eq!(e.target, FULL);
            let y = replace(&x, &parse(&x, p).unwrap(), &decode(FULL).unwrap()).unwrap();
            assert_eq!(sha(&y), e.after);
            assert_eq!(y, fixture(p, offset, FULL));
            let again = plan(p, &y, Offer::Hd).unwrap();
            assert_eq!(again.before, again.after);
            assert!(plan(p % 4 + 1, &x, Offer::Hd).is_err());
        }
    }
}
#[test]
fn narrow_routes_preserve_other_formats() {
    for (a, b) in [
        ("26095707150750", "290957071507503d04c0"),
        ("2c0957071507503d1ec05f7e07", "290957071507503d04c0"),
        (
            "2c095707150750570701670407",
            "2f0957071507505707013d04c0670407",
        ),
        (
            "320957071507505707013d1ec05f7e07670407",
            "2f0957071507505707013d04c0670407",
        ),
    ] {
        let x = fixture(2, 128, a);
        assert_eq!(plan(2, &x, Offer::Core).unwrap().target, b);
    }
}
#[test]
fn reject_ambiguous_damaged_and_overfull() {
    for bad in [
        "29095707150750150750",
        "26095707150050",
        "2f0957071507505707016704074d0200",
    ] {
        assert!(plan(1, &fixture(1, 128, bad), Offer::Hd).is_err());
    }
    let mut b = fixture(3, 256, STOCK);
    b[0] = 1;
    assert!(plan(3, &b, Offer::Hd).is_err());
    b[0] = 0;
    for i in [2, 5, 6, 9, 14, 59, 127] {
        let mut y = b.clone();
        y[256 + i] ^= 1;
        assert!(plan(3, &y, Offer::Hd).is_err());
    }
    let mut t = fixture(4, 128, STOCK);
    t[128 + 126] = 2;
    t[255] = sum(&t[128..255]).wrapping_neg();
    assert!(plan(4, &t, Offer::Hd).is_err());
    let data = &mut t[128..256];
    data[2] = 109;
    data[27..109].copy_from_slice(&[0x41, 1].repeat(41));
    data[109..127].fill(2);
    data[127] = sum(&data[..127]).wrapping_neg();
    assert!(parse(&t, 4).is_ok());
    assert!(plan(4, &t, Offer::Hd).is_err());
}
