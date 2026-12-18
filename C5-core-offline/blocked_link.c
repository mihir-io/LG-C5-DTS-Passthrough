// SPDX-License-Identifier: GPL-2.0-only
/* PC-only extension to the private C5 replay. No OS or device interfaces.
 * The original path can run concurrently with a read-only DSP query.
 * A control writer instead needs a completed call and an unshared card.
 * No attempt to unlock, cancel or re-enter the original operation. */
#define C5_TIMEOUT_LAB
#include "driver_link.c"

enum drained_evidence {
    CALL_RETURNED=1, CARD_FREE=2, DRIVER_FREE=4, QUEUE_EMPTY=8,
    PERMIT_REVOKED=16, OWNER_RECHECKED=32, ALL_DRAINED=63
};
struct drain {
    ms when_us;
    word evidence, generation, version, serial, kind, reserved;
};
_Static_assert(sizeof(struct drain)==32,"drain record");

/* A failed call cannot grant another command. At most authorize one
 * readback of the next state for a previously issued cleanup request.
 * The original session stays terminal. Its reply is never forwarded. */
word c5_after_return(struct link *checkpoint,const struct link *dead,
                     const struct alarm *timer,const volatile struct lease *old,
                     const volatile struct lease *next,const struct drain *d)
{
    const struct reservation *r=&timer->r;
    const struct frame *f=&dead->before.f;
    const struct reply *cmd=&dead->pending;
    const struct port *p=&checkpoint->session;
    ms now=next->clock_us;
    if (timer->state!=TRIPPED || r->conditions!=ALL_GUARDS || !r->decoder ||
        timer->last_us < timer->due_us || d->evidence!=ALL_DRAINED || d->reserved ||
        d->generation!=r->generation || d->version!=r->version || d->serial!=r->serial ||
        !d->serial || d->kind!=cmd->io || old==next || old->enabled || next->enabled!=1 ||
        old->generation!=d->generation || next->generation!=d->generation ||
        old->version!=d->version || next->version!=d->version ||
        old->loss_count!=next->loss_count || old->loss_count!=checkpoint->vetoes ||
        old->clock_us!=d->when_us || d->when_us<timer->last_us || now<d->when_us ||
        now-d->when_us>=TICK*1000 || !r->cleanup_us || r->cleanup_us>r->started_us ||
        /* Reserve a full fresh read interval before admission. Nothing
         * here can extend the original terminal deadline. */
        now-r->cleanup_us>=(CLEANUP_MS-TICK)*1000)
        return refuse(checkpoint,LEASE_LOST);
    if (dead==checkpoint || checkpoint->armed || checkpoint->invalid || !checkpoint->seq ||
        checkpoint->seq!=dead->seq || dead->armed || dead->invalid!=LEASE_LOST ||
        checkpoint->version!=d->version || checkpoint->generation!=d->generation ||
        p->fault || p->local || !p->live || !p->cleanup || p->held!=HOLD ||
        p->cleanup*1000!=r->cleanup_us || p->serial+1!=d->serial || p->decoder!=r->decoder ||
        p->controller!=r->controller || p->bin!=r->bin || p->gain!=r->gain ||
        !matches(&p->owner,&r->owner,sizeof p->owner) || f->serial!=r->serial ||
        !matches(&f->q.target,&r->owner,sizeof r->owner) || f->decoder!=r->decoder ||
        f->mutes!=HOLD || !(f->topology&FENCED) || f->external!=EXTERNAL)
        return refuse(checkpoint,BAD_SCOPE);
    /* Each listed command has an explicit postcondition in c5_hardware.
     * No allocation, start, unmute, publication or speculative retry. */
    if (cmd->io<INPUT_DROP || cmd->io>MODE_ZERO || f->q.op<DROP_INPUT ||
        f->q.op>STOP_DECODER) return refuse(checkpoint,NOT_PENDING);
    struct reply replay;
    struct port candidate;
    copy_bytes(&candidate,p,sizeof candidate);
    if (c5_hardware(&candidate,f,&replay)!=cmd->io || !candidate.step ||
        !matches(&replay,cmd,sizeof replay)) return refuse(checkpoint,RACE);
    /* The interrupted path was refused after issue. Verify its step
     * against our own reconstruction, never adopt its mutable state. */
    candidate.fault=1;
    if (!matches(&candidate,&dead->session,sizeof candidate))
        return refuse(checkpoint,RACE);
    candidate.fault=0;
    candidate.local=1;
    candidate.bound=0;
    /* Fresh verification pair. Preserve the original cleanup deadline. */
    candidate.started=now/1000;
    copy_bytes(&checkpoint->session,&candidate,sizeof candidate);
    checkpoint->checked_us=now;
    checkpoint->verified_revision=0;
    return OK_LINK;
}
