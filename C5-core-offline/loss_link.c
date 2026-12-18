// SPDX-License-Identifier: GPL-2.0-only
/* Private replay, with the earlier primary recovery path kept unchanged. */
#define c5_after_return c5_after_primary_return
#include "blocked_link.c"
#undef c5_after_return

/* A local PEER_LOST has no decoder in its wire request. Its actual
 * decoder must already be pinned independently at every other layer.
 * A late local setter can only advance to verification of that exact
 * step. It never obtains a new cleanup budget or issues a command here. */
word c5_after_return(struct link *s,const struct link *dead,
                     const struct alarm *timer,const volatile struct lease *old,
                     const volatile struct lease *next,const struct drain *d)
{
    const struct port *p=&s->session;
    if (!p->local)
        return c5_after_primary_return(s,dead,timer,old,next,d);
    const struct reservation *r=&timer->r;
    const struct frame *f=&dead->before.f;
    const struct reply *cmd=&dead->pending;
    const ms now=next->clock_us;
    if (timer->state!=TRIPPED || timer->last_us<timer->due_us ||
        r->conditions!=ALL_GUARDS || !r->decoder || !r->cleanup_us ||
        r->cleanup_us>r->started_us || now<r->cleanup_us ||
        now-r->cleanup_us>=(CLEANUP_MS-TICK)*1000 ||
        d->evidence!=ALL_DRAINED || d->reserved || d->when_us<timer->last_us ||
        now<d->when_us || now-d->when_us>=TICK*1000 || old->clock_us!=d->when_us ||
        old==next || old->enabled || next->enabled!=1 ||
        d->version!=r->version || d->generation!=r->generation ||
        old->version!=r->version || next->version!=r->version ||
        old->generation!=r->generation || next->generation!=r->generation ||
        old->loss_count!=next->loss_count || old->loss_count!=s->vetoes)
        return refuse(s,LEASE_LOST);
    if (s==dead || s->armed || s->invalid || !s->seq || s->seq!=dead->seq ||
        dead->armed || dead->invalid!=LEASE_LOST || s->generation!=r->generation ||
        s->version!=r->version || !p->live || p->local!=1 || p->fault || p->held!=HOLD ||
        p->cleanup*1000!=r->cleanup_us || p->decoder!=r->decoder || p->gain!=r->gain ||
        p->controller!=r->controller || p->bin!=r->bin || !r->serial ||
        !matches(&p->owner,&r->owner,sizeof p->owner) || p->serial+1!=r->serial ||
        f->serial!=r->serial || d->serial!=r->serial || d->kind!=cmd->io ||
        !matches(&f->q.target,&p->owner,sizeof p->owner) || f->decoder!=p->decoder ||
        f->external!=EXTERNAL || f->mutes!=HOLD || !(f->topology&FENCED))
        return refuse(s,BAD_SCOPE);
    if (f->q.op!=PEER_LOST || f->q.decoder || p->expected<DROP_INPUT ||
        p->expected>STOP_DECODER || cmd->io<INPUT_DROP || cmd->io>MODE_ZERO)
        return refuse(s,NOT_PENDING);
    struct reply replay;
    struct port v;
    copy_bytes(&v,p,sizeof v);
    if (c5_hardware(&v,f,&replay)!=cmd->io || !v.step || v.pending!=p->expected ||
        !v.local || v.bound || !matches(cmd,&replay,sizeof replay))return refuse(s,RACE);
    v.fault=1;
    if (!matches(&v,&dead->session,sizeof v))return refuse(s,RACE);
    v.fault=0;
    v.started=now/1000;
    copy_bytes(&s->session,&v,sizeof v);
    s->checked_us=now;
    s->verified_revision=0;
    return OK_LINK;
}
