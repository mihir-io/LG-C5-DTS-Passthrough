// SPDX-License-Identifier: GPL-2.0-only
/* Session observer. FD 3 leads only to the independent stop process. FD 4
 * supplies coherent, already isolated telemetry. No actuator descriptor. */
#include <string.h>
#include "device.h"
#include "build/silent.h"

static int notify(struct notice *n, word kind, ms now)
{
    n->when=now;
    n->kind=kind;
    return put_packet(OWNER_FD,n,sizeof *n);
}

static word inspect(struct telemetry *t, struct notice *n, struct session *s, ms now)
{
    const struct binding *b=&n->target;
    struct sample *v=&t->v;
    if (t->observed<b->origin || t->observed>now || now-t->observed>MAX_AGE_MS ||
        !t->sequence || t->sequence!=n->sequence+1 || t->sink!=b->sink || t->output!=3 ||
        v->epoch!=b->epoch || v->adec!=b->adec || v->dsp_uid!=b->uid ||
        v->decoder_uid==b->sink || v->flags!=REQUIRED_FLAGS ||
        memcmp(t->burst,silent,sizeof t->burst)) return DONE;
    v->clock_ms=(word)(now-b->origin);
    v->observed_ms=(word)(t->observed-b->origin);
    word previous=n->sequence;
    n->sequence=t->sequence;
    if (v->event==STATUS) {
        struct report r;
        if (t->size!=sizeof t->status || !c5_active_path(s,v)) return DONE;
        const struct context c={t->output,v->epoch,v->adec,v->dsp_uid,v->decoder_uid,
            t->sink,b->sink,v->flags,t->sequence,previous,v->observed_ms,v->clock_ms};
        c5_report(s,&c,t->status,t->size,&r);
        if (r.captured) {
            n->format=r.format;
            n->channels=r.channels;
            n->hz=r.hz;
            n->acmod=r.acmod;
        }
        if (r.disposition==WAIT_MUTED) return 0;
        return r.finding==DTS_CORE_CANDIDATE && s->candidate ? CORE_CANDIDATE : DONE;
    }
    if (t->size || v->event>PROGRESS) return DONE;
    struct plan p;
    word a=c5_step(s,v,&p,t->burst,sizeof t->burst);
    n->decoder=s->decoder_uid;
    if (a==RESTORE && p.reason==CORE_OBSERVED && s->candidate) return CORE_CANDIDATE;
    if (a==HOLD_MUTED) return ADVANCE;
    if (a==ACCEPT_CORE || a==REQUEST_BYPASS || a==PREPARE_DSP) return 0;
    return DONE;
}

int main(void)
{
    struct notice n={0};
    struct session s={0};
    word first_frames=0, first_in=0, first_irq=0;
    struct pollfd fds[]={{OWNER_FD,POLLIN,0},{FEED_FD,POLLIN,0}};
    if (!local_pair(OWNER_FD) || !local_pair(FEED_FD)) return DECLINED;
    ms now=clock_ms(), startup=now+MAX_AGE_MS;
    int ready;
    do ready=wait_packet(fds,2,startup,&now); while (!ready);
    if (ready!=1 || fds[0].revents!=POLLIN ||
        !get_packet(OWNER_FD,&n.target,sizeof n.target) || !valid(&n.target,now) ||
        !notify(&n,LISTENING,now)) return DECLINED;
    ms end=n.target.origin+WINDOW_MS, gap=n.target.origin+MAX_GAP_MS+1;
    while (now<end && now<gap) {
        ms limit=end<gap?end:gap;
        ms pending=n.target.origin+s.event_ms+MAX_AGE_MS+1;
        if (s.event_seq && pending<limit) limit=pending;
        ready=wait_packet(fds,2,limit,&now);
        if (ready<0 || fds[0].revents ||
            c5_poll(&s,(word)(now-n.target.origin))==RESTORE) break;
        if (!ready) continue;
        struct telemetry t;
        if (fds[1].revents!=POLLIN || !get_packet(FEED_FD,&t,sizeof t)) break;
        if (s.event_seq && (t.v.source_frames<first_frames ||
            t.v.es_in<first_in || t.v.irq<first_irq)) break;
        word kind=inspect(&t,&n,&s,now);
        if (!kind && s.event_seq) {
            first_frames=t.v.source_frames;
            first_in=t.v.es_in;
            first_irq=t.v.irq;
        }
        if (!kind) continue;
        /* Queue time counts toward evidence age. The receiver checks
         * the older of the two observations again on delivery. */
        ms evidence=now;
        if (kind==ADVANCE) evidence=n.target.origin+s.last_observed;
        if (kind==CORE_CANDIDATE) {
            n.event_sequence=s.event_seq;
            n.event_ms=s.event_ms;
            n.progress_ms=s.last_observed;
            evidence=n.target.origin+(s.last_observed<s.event_ms?s.last_observed:s.event_ms);
        }
        if (!notify(&n,kind,evidence)) return UNRESOLVED;
        if (kind!=ADVANCE) return STOPPED; /* Only the stop process verifies recovery. */
        gap=now+MAX_GAP_MS+1;
    }
    return notify(&n,DONE,now) ? STOPPED : UNRESOLVED;
}
