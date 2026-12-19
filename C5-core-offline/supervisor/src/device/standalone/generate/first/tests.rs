use super::super::tests::{confirm, request};
use super::*;

const STOCK: &str = "2c0f7f07150750570600675400";
const BROAD: &str = "320f7f071507505706003d1ec05f7e07675400";
const HD: &str = "320f7f071507505706003d04c05f5401675400";

fn trial(port: usize) -> Trial {
    Trial {
        plan: request(port, port % 4 + 1, STOCK, BROAD, false),
        epoch: 7,
        call: Invocation {
            ticket: Ticket {
                port,
                epoch: 7,
                attempt: 2,
            },
            selector: 32,
            audio: BROAD.into(),
            speaker: "835f0000".into(),
        },
        assembled: None,
        readback: None,
    }
}

#[test]
fn separate_assembly_from_independent_readback() {
    for port in 1..=4 {
        let mut t = trial(port);
        let ticket = t.call.ticket;
        assert_eq!(run(&t).unwrap()["local_audio"], HD);
        let assembled = edid::hex(&edid::fixture(
            port,
            if port.is_multiple_of(2) { 128 } else { 256 },
            HD,
        ));
        t.assembled = Some(Observation {
            ticket,
            image: assembled.clone(),
        });
        assert_eq!(run(&t).unwrap()["phase"], "assembled");
        t.readback = Some(Observation {
            ticket,
            image: t.plan.stock.clone(),
        });
        assert_eq!(run(&t), Err("driver readback mismatch"));
        t.readback = Some(Observation {
            ticket,
            image: assembled,
        });
        assert_eq!(run(&t).unwrap()["phase"], "readback_match");
        t.readback.as_mut().unwrap().ticket.attempt -= 1;
        assert_eq!(run(&t), Err("stale readback"));
        t.assembled.as_mut().unwrap().ticket.epoch += 1;
        assert_eq!(run(&t), Err("generation superseded"));
    }
}

#[test]
fn wrong_socket_selector_speaker_or_generation_defers() {
    for n in 0..8 {
        let mut t = trial(3);
        match n {
            0 => t.call.ticket.port = 1,
            1 => t.call.selector = 9,
            2 => t.call.speaker.clear(),
            3 => t.call.audio = STOCK.into(),
            4 => t.call.ticket.epoch += 1,
            5 => t.call.ticket.attempt = 0,
            6 => t.plan.after.services += 1,
            _ => {
                t.assembled = Some(Observation {
                    ticket: t.call.ticket,
                    image: t.plan.proposed.clone(),
                })
            }
        }
        assert!(run(&t).is_err());
    }
}

#[test]
fn builtin_override_is_local_to_this_call() {
    let optical = "2c095707150750570701670407";
    for (selector, proposed) in [(9, optical), (19, "320957071507505707013d1ec05f7e07670407")] {
        let mut t = trial(3);
        t.plan = request(3, 2, optical, proposed, true);
        t.call.selector = selector;
        t.call.audio.clear();
        confirm(&mut t.plan.before, Route::Optical);
        t.plan.after = t.plan.before.clone();
        assert_eq!(
            run(&t).unwrap()["local_audio"],
            "2f0957071507505707013d04c0670407"
        );
        t.plan.before.core_for = None;
        t.plan.after = t.plan.before.clone();
        let reset = run(&t).unwrap();
        if selector == 9 {
            assert!(reset["local_audio"].is_null())
        } else {
            assert_eq!(reset["local_audio"], optical)
        }
    }
}
