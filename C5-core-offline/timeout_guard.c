// SPDX-License-Identifier: GPL-2.0-only
#include "timeout_guard.h"

static int same_owner(const struct reservation *a,const struct reservation *b)
{
    const struct binding *x=&a->owner,*y=&b->owner;
    return x->origin==y->origin && x->magic==y->magic && x->epoch==y->epoch &&
      x->adec==y->adec && x->uid==y->uid && x->sink==y->sink && !x->reserved && !y->reserved &&
      a->generation==b->generation && a->version==b->version && a->decoder==b->decoder &&
      a->gain==b->gain && a->controller==b->controller && a->bin==b->bin;
}
static int valid_arm(const struct reservation *r,ms now)
{
    const struct binding *x=&r->owner;
    const word ids[]={x->uid,x->sink,r->gain,r->controller,r->bin,r->decoder};
    /* Decoder zero covers the allocation wait only. The standby entry
     * separately requires a confirmed nonzero instance before any write. */
    for (word i=0;i<(r->decoder?6u:5u);i++) {
        if (!ids[i]) return 0;
        for (word j=0;j<i;j++) if (ids[j]==ids[i]) return 0;
    }
    return x->origin && x->origin<=UINT64_MAX/1000-WINDOW_MS-CLEANUP_MS &&
      x->magic==MAGIC && x->epoch && !x->reserved && x->adec<2 &&
      r->generation && r->version && r->serial && r->conditions==ALL_GUARDS &&
      r->started_us>=x->origin*1000 && now>=r->started_us &&
      (!r->cleanup_us || (r->cleanup_us>=x->origin*1000 &&
        r->cleanup_us<=(x->origin+WINDOW_MS)*1000 && r->cleanup_us<=r->started_us));
}
/* No call can postpone an outstanding deadline. A missed deadline cannot
 * become normal again, even if the original reply and FINISH arrive together. */
word c5_alarm(struct alarm *a,const struct reservation *r,ms now,word op)
{
    if (a->state==LOCKED || a->state==TRIPPED) return a->state;
    if (now<a->last_us || !valid_arm(r,now) ||
        (a->state!=EMPTY && !same_owner(&a->r,r)))
        return a->state=LOCKED;
    a->last_us=now;
    if (op==PIN) {
        if ((a->state!=EMPTY && a->state!=IDLE_HELD) ||
            (a->state==IDLE_HELD && (r->serial!=a->r.serial+1 ||
              r->started_us<a->r.started_us ||
              (a->r.cleanup_us && r->cleanup_us!=a->r.cleanup_us))))
            return a->state=LOCKED;
        for (word i=0;i<sizeof *r;i++)
            ((volatile unsigned char *)&a->r)[i]=((const unsigned char *)r)[i];
        ms stop=r->cleanup_us ? r->cleanup_us+CLEANUP_MS*1000 :
                                (r->owner.origin+WINDOW_MS)*1000;
        if (r->started_us>=stop) return a->state=LOCKED;
        a->due_us=stop-r->started_us<TICK*1000 ? stop : r->started_us+TICK*1000;
        a->state=WAITING;
    }
    if (a->state!=WAITING || a->r.serial!=r->serial ||
        a->r.started_us!=r->started_us || a->r.cleanup_us!=r->cleanup_us ||
        op<PIN || op>LOST_WORKER) return a->state=LOCKED;
    if (op==LOST_WORKER || now>=a->due_us) return a->state=TRIPPED;
    if (op==FINISH_PAIR) a->state=IDLE_HELD;
    return a->state;
}

/* Check the independent mute latch at the modeled peripheral, including
 * indirect format, channel and output setup writes. This survives loss
 * of the property worker. No software state can unmute a pinned output. */
word c5_permit_release(const struct alarm *a,word uid)
{
    if (!a->state) return 1;
    if (!a->r.owner.sink) return 0;
    return uid && uid!=a->r.owner.sink && uid!=a->r.controller && uid!=a->r.gain;
}
