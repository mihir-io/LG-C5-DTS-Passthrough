/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef C5_OUTPUT_H
#define C5_OUTPUT_H
#include "core.h"

enum disposition { FORWARD_CONTROL, UNRELATED, DISCARD, ABORT_AND_RESTORE, WAIT_MUTED };
enum finding {
    CONTROL, OTHER_OUTPUT, LATE, BAD_LENGTH, WRONG_SESSION, STALE,
    LOST_GUARDS, BAD_TRANSPORT, PCM_FALLBACK, DIFFERENT_CODEC,
    UNASSIGNED, UNTYPED, NO_PROGRESS, DTS_CORE_CANDIDATE, EARLY_CORE, CONFLICT
};
struct context {
    word output, epoch, adec, uid, decoder_uid, sink, bound_sink, flags;
    word sequence, prior_sequence, observed_ms, now;
};
struct report {
    word disposition, finding, captured, format, channels, hz, acmod;
};
word c5_report(struct session *, const struct context *, const unsigned char *,
               word, struct report *);
#endif
