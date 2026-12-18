// SPDX-License-Identifier: GPL-2.0-only
/* Offline status decisions for the C5 33.31.69 audio lab. The payload
 * contains four little-endian words. All other fields are observations
 * supplied by the lab, never inferred from the payload itself. */
#include "output.h"

static word le32(const unsigned char *p)
{
    return p[0] | (word)p[1] << 8 | (word)p[2] << 16 | (word)p[3] << 24;
}

static word stop(struct session *s, struct report *r, word why)
{
    r->finding = why;
    if (s->phase == IDLE || s->phase == CLOSED)
        return r->disposition = DISCARD;
    s->phase = CLOSED;
    return r->disposition = ABORT_AND_RESTORE;
}

/* Admission is deliberately asymmetric. A stock control can exercise the
 * original routine only outside an experiment. The pinned DSP1 selector
 * predicts 5. No event authorizes unmute or renews the deadline. */
word c5_report(struct session *s, const struct context *c, const unsigned char *p,
               word len, struct report *r)
{
    *r = (struct report){0};
    if (c->output != 3) {
        r->finding = OTHER_OUTPUT;
        return r->disposition = UNRELATED;
    }
    if (s->phase == CLOSED) return stop(s, r, LATE);
    if (!p || len != 16) return stop(s, r, BAD_LENGTH);
    if (s->phase != IDLE) {
        if (c->epoch != s->epoch || c->adec != s->adec || c->uid != s->uid ||
            !s->decoder_uid || c->decoder_uid != s->decoder_uid ||
            !c->bound_sink || c->sink != c->bound_sink)
            return stop(s, r, WRONG_SESSION);
        if (c->flags != REQUIRED_FLAGS) return stop(s, r, LOST_GUARDS);
        if (!c->sequence || c->sequence <= c->prior_sequence ||
            c->now < s->checked_ms || c->observed_ms < s->last_ms ||
            c->observed_ms > c->now || c->now - c->observed_ms > MAX_AGE_MS ||
            c->now - s->begin_ms >= WINDOW_MS || c->now - s->last_ms > MAX_GAP_MS)
            return stop(s, r, STALE);
        s->checked_ms = c->now;
    }

    /* No name lookup. Retain a bounded numeric record for the owner. */
    r->captured = 1;
    r->format = le32(p);
    r->channels = le32(p+4);
    r->hz = le32(p+8);
    r->acmod = le32(p+12);
    if (s->phase == IDLE) {
        if (!c5_status_allowed(s, c->output, r->format))
            return stop(s, r, r->format == 5 ? UNASSIGNED : UNTYPED);
        /* Restrict reference fixtures to tested channel/rate inputs. */
        if (r->channels != 2 || (r->hz != 48000 && r->hz != 192000) ||
            r->acmod > 7)
            return stop(s, r, BAD_TRANSPORT);
        r->finding = CONTROL;
        return r->disposition = FORWARD_CONTROL;
    }
    if (r->channels != 2 || r->hz != 48000 || r->acmod > 7)
        return stop(s, r, BAD_TRANSPORT);
    if (s->event_seq) return stop(s, r, CONFLICT);
    if (r->format == 5 && (s->phase==CONFIGURED || s->phase==MEASURING)) {
        if (s->phase==MEASURING && c->now-s->last_observed>MAX_AGE_MS)
            return stop(s,r,STALE);
        s->event_seq = c->sequence;
        s->event_ms = c->observed_ms;
        if (s->phase==CONFIGURED) {
            r->finding = EARLY_CORE;
            return r->disposition = WAIT_MUTED;
        }
        s->candidate = 1;
        return stop(s,r,DTS_CORE_CANDIDATE);
    }
    if (s->phase != MEASURING) return stop(s, r, NO_PROGRESS);
    if (r->format == 0) return stop(s, r, PCM_FALLBACK);
    if (r->format <= 4) return stop(s, r, DIFFERENT_CODEC);
    return stop(s, r, UNTYPED);
}
