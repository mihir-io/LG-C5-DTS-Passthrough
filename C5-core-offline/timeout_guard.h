/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef C5_TIMEOUT_GUARD_H
#define C5_TIMEOUT_GUARD_H
#include "device.h"

/* Private, offline only. A timer has no DSP calls, no route controls, no
 * unmute transition and no input from the player or telemetry observer. */
enum timer_op { PIN=1, POLL_TIMER, FINISH_PAIR, LOST_WORKER };
enum timer_state { EMPTY, WAITING, IDLE_HELD, TRIPPED, LOCKED };
enum condition {
    HELD=1, SOURCE_STOP=2, OUTPUT_BLOCK=4, NO_SHARED_WAIT=8,
    STABLE_OWNER=16, LOCAL_TIMER=32, ALL_GUARDS=63
};
struct reservation {
    struct binding owner;
    ms started_us, cleanup_us;
    word generation, version, serial, decoder, gain, controller, bin, conditions;
};
struct alarm {
    struct reservation r;
    ms last_us, due_us;
    word state, reserved;
};
_Static_assert(sizeof(struct reservation)==80 && sizeof(struct alarm)==104,"guard ABI");
word c5_alarm(struct alarm *, const struct reservation *, ms, word);
word c5_permit_release(const struct alarm *,word);
#endif
