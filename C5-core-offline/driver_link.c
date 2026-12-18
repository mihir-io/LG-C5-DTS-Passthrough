// SPDX-License-Identifier: GPL-2.0-only
/* Offline audio adapter. Only the private C5 replay binds these typed
 * functions. No symbol lookup, live registration, device access or paths. */
#include "hardware.h"

struct mixer_value {
    unsigned char prefix[72];
    ms values[128];
};
_Static_assert(__builtin_offsetof(struct mixer_value,values)==72,"C5 mixer layout");
typedef int (*control)(void *,struct mixer_value *);
struct stock_audio {
    control mute_read, mute_write, route_read, route_write, stop_read, stop_write;
    int (*query)(word,const char *,word *);
    int (*property)(word,const char *,...);
    void (*mute)(word);
};
/* The simulator populates this private table from its verified image, then
 * makes it read-only. No function addresses arrive in an audio message. */
const volatile struct stock_audio lab_audio={0};

enum capability {
    DRIVER_SERIALIZED=1, MATCHED_GRAPH=2, OUTPUT_VETO=4, GAIN_VETO=8,
    PERIPHERAL_EVIDENCE=16, DRIVER_CLOCK=32, LOCAL_STOP=64, ALL_CAPS=127
};
struct evidence {
    struct frame f;
    word caps, generation, vetoes;
    word shadow, bank_a, bank_b, applied_a, applied_b;
};
struct link {
    struct port session;
    struct evidence before;
    struct reply pending;
    word armed, invalid, seq, generation, vetoes;
    ms checked_us;
    word version,input_revision,verified_revision,verified_version;
    ms verified_ms;
    word prior_input[6];
};
/* Read only from the independent simulator, never from an observer packet.
 * A real driver would need to hold the corresponding audio lock as well. */
struct lease {
    ms clock_us;
    word generation, version, enabled, loss_count;
    /* Zero means no trusted notification of input-property changes. */
    word input_revision;
};
enum failure {
    OK_LINK, NO_BINDING, BAD_SCOPE, BAD_LEVEL, BAD_ROUTE, BAD_STOP,
    BAD_PROP, BAD_DECODER, RACE, TOO_LATE, ENDPOINT, WRITE_FAILED, NOT_PENDING,
    LEASE_LOST
};
_Static_assert(sizeof(struct evidence)==224 && sizeof(struct link)<=768,"driver link layout");

static void copy_bytes(void *d,const void *s,word n)
{
    for (word i=0;i<n;i++) ((volatile unsigned char *)d)[i]=((const unsigned char *)s)[i];
}
static int matches(const void *a,const void *b,word n)
{
    for (word i=0;i<n;i++) if (((const unsigned char *)a)[i]!=((const unsigned char *)b)[i]) return 0;
    return 1;
}
static void clear_bytes(void *d,word n)
{
    for (word i=0;i<n;i++) ((volatile unsigned char *)d)[i]=0;
}
static word refuse(struct link *s,word why)
{
    s->session.fault=1;
    s->invalid=why;
    s->armed=0;
    return why;
}
static word check_lease(struct link *s,const struct evidence *obs,
                        const volatile struct lease *lease,ms oldest)
{
    const struct frame *f=&obs->f;
    ms now=lease->clock_us;
    if (!lease->enabled || !lease->version || lease->version!=s->version ||
        lease->generation!=obs->generation || lease->loss_count!=obs->vetoes)
        return LEASE_LOST;
    if (now<s->checked_us || now/1000<f->now || oldest>now/1000 ||
        now-oldest*1000>=TICK*1000 || f->q.target.origin>now/1000 ||
        (f->q.op<=READY && now/1000-f->q.target.origin>=MAX_AGE_MS) ||
        ((f->q.op==HANDOFF || f->q.op==CHECK_ACTIVE) &&
         now/1000-f->q.target.origin>=WINDOW_MS) ||
        (s->session.cleanup && now/1000-s->session.cleanup>=CLEANUP_MS))
        return TOO_LATE;
    s->checked_us=now;
    return OK_LINK;
}
static int get(const volatile struct lease *l,word uid,const char *key,word *v)
{
    *v=~0u;
    return l->enabled && !lab_audio.query(uid,key,v) && l->enabled && *v!=~0u;
}
static word acquire(struct link *s,struct evidence *obs,word preliminary,const volatile struct lease *l)
{
    struct frame *f=&obs->f;
    const struct binding *b=&f->q.target;
    if (!lab_audio.mute_read || !lab_audio.mute_write || !lab_audio.route_read ||
        !lab_audio.route_write || !lab_audio.stop_read || !lab_audio.stop_write ||
        !lab_audio.query || !lab_audio.property || !lab_audio.mute ||
        obs->caps!=ALL_CAPS || !obs->generation) return NO_BINDING;
    if (s->generation && s->generation!=obs->generation) return BAD_SCOPE;
    if (b->adec>1 || !b->uid || !b->sink || !b->epoch || b->magic!=MAGIC ||
        !matches(b,&f->seen,sizeof *b) || !f->bin || !f->gain || !f->controller ||
        !f->bypass || !f->serial || f->error) return BAD_SCOPE;
    if (s->session.serial && (!matches(&s->session.owner,b,sizeof *b) ||
        f->bin!=s->session.bin || f->gain!=s->session.gain ||
        f->controller!=s->session.controller || f->bypass!=s->session.bypass))
        return BAD_SCOPE;
    if (f->sampled>f->now || f->now-f->sampled>TICK || f->now<b->origin) return TOO_LATE;

    struct mixer_value a;
    clear_bytes(&a,sizeof a);
    if (lab_audio.mute_read(0,&a) || a.values[5]>1) return BAD_LEVEL;
    word mixer=(word)a.values[5],control_mute,gi,go;
    if (!get(l,f->controller,"mute-output",&control_mute) ||
        !get(l,f->gain,"mute-input",&gi) || !get(l,f->gain,"mute-output",&go) ||
        control_mute>1 || gi>1 || go>1 || obs->applied_a>1 || obs->applied_b>1)
        return BAD_LEVEL;
    word mask=((obs->shadow>>18)&1u) | (((obs->bank_a>>18)&1u)<<1) |
        (((obs->bank_b>>18)&1u)<<2) | (mixer<<3) | (f->mutes&16u) |
        (control_mute<<5) | (gi<<6) | (go<<7);
    if (mask!=f->mutes) return BAD_LEVEL;
    /* A write mirror alone cannot stand in for the downstream latch.
     * Loss of either source makes that layer unconfirmed. */
    if (!obs->applied_a) f->mutes&=~2u;
    if (!obs->applied_b) f->mutes&=~4u;
    if (obs->vetoes!=s->vetoes) f->external&=~NO_STOCK_CALLBACK;

    if (lab_audio.route_read(0,&a)) return BAD_ROUTE;
    for (word i=0;i<5;i++) if (a.values[i]!=f->route[i]) return BAD_ROUTE;
    if (lab_audio.stop_read(0,&a) || a.values[b->adec*2]!=b->adec ||
        a.values[b->adec*2+1]!=!!(f->topology&DECODER_STOPPED)) return BAD_STOP;
    /* Only an unchanged, independently versioned input can supply the
     * preliminary comparison. Never reuse a decoder identity or mute.
     * The commit pass always reads all six properties from the driver. */
    int reuse=preliminary && s->input_revision &&
        s->verified_revision==s->input_revision && s->version==s->verified_version &&
        f->sampled>=s->verified_ms && f->now-s->verified_ms<=TICK &&
        matches(s->prior_input,f->dsp,sizeof f->dsp);
    const char *keys[]={"codec","mode","data-drop-mode","drop-output-data","start","drop"};
    for (word i=0;!reuse && i<6;i++) {
        word v;
        if (!get(l,b->uid,keys[i],&v) || v!=f->dsp[i]) return BAD_PROP;
    }
    if (f->decoder) {
        word live;
        if (!get(l,f->bin,"decoder-uid",&live) || !live || live!=f->decoder ||
            live==f->bin || live==b->uid || live==b->sink) return BAD_DECODER;
    } else if (!(f->topology&DECODER_STOPPED) || s->session.decoder) {
        return BAD_DECODER;
    }
    return OK_LINK;
}

static word timed_read(struct link *s, struct evidence *obs, const volatile struct lease *lease,
                       ms oldest, word preliminary)
{
    word why=check_lease(s,obs,lease,oldest);
    if (why) return why;
    if (lease->input_revision!=s->input_revision) return LEASE_LOST;
    word read_error=acquire(s,obs,preliminary,lease);
    /* A missing DSP reply can block until the stock timeout. Even an
     * unsuccessful read must account for elapsed time and lease loss. */
    why=check_lease(s,obs,lease,oldest);
    if (why) return why;
    if (lease->input_revision!=s->input_revision) return LEASE_LOST;
    return read_error;
}

/* Exact command set. The only mute value that can be issued is 1. */
static int issue(const struct link *s)
{
    const struct reply *r=&s->pending;
    const struct port *p=&s->session;
    const word uid=r->uid;
    struct mixer_value a;
    clear_bytes(&a,sizeof a);
    switch (r->io) {
    case COMPLETE: case CONTINUE_LOCAL: case LOCAL_QUIET: case SEAL:
        return 0;
    case HOLD_HAL:
        if (uid!=p->owner.sink || r->value[0]!=1) return -1;
        lab_audio.mute(1);
        return 0;
    case MUTE_CTL81:
        if (uid!=81 || r->value[0]!=32 || r->value[1]!=1) return -1;
        a.values[0]=32;
        a.values[1]=1;
        return lab_audio.mute_write(0,&a);
    case MUTE_GAIN_IN: case MUTE_GAIN_OUT:
        if (uid!=p->gain || r->value[0]!=1) return -1;
        return lab_audio.property(uid,r->io==MUTE_GAIN_IN?"mute-input=%d":"mute-output=%d",1);
    case ROUTE_CTL92:
        if (uid!=92) return -1;
        for (word i=0;i<5;i++) {
            if (r->value[i]!=s->before.f.route[i]) return -1;
            a.values[i]=r->value[i];
        }
        return lab_audio.route_write(0,&a);
    case STOP_CTL22:
        if (uid!=22 || !p->decoder || r->value[0]!=p->owner.adec) return -1;
        a.values[0]=p->owner.adec;
        return lab_audio.stop_write(0,&a);
    default: break;
    }
    if (uid!=p->owner.uid) return -1;
    switch (r->io) {
    case INPUT_DROP: return lab_audio.property(uid,"drop=%d",1);
    case INPUT_HALT: return lab_audio.property(uid,"start=%d",0);
    case CODEC_ZERO: return lab_audio.property(uid,"codec=%d",0);
    case DROP_DATA: return lab_audio.property(uid,"drop-output-data=%d",1);
    case MODE_ZERO: return lab_audio.property(uid,"mode=%d",0);
    default: return -1;
    }
}

/* The caller holds one audio ownership lease across both reads and the
 * operation. The second read detects changes. It cannot replace the lease.
 * pending stays private until commit. Responses cannot select commands. */
word c5_link_prepare(struct link *s,struct evidence *obs,struct reply *out,
                     const volatile struct lease *lease)
{
    clear_bytes(out,sizeof *out);
    if (s->invalid || s->armed) return refuse(s,NOT_PENDING);
    if (!s->seq) s->version=lease->version;
    s->input_revision=lease->input_revision;
    word why=timed_read(s,obs,lease,obs->f.sampled,1);
    if (why) return refuse(s,why);
    s->generation=obs->generation;
    copy_bytes(&s->before,obs,sizeof *obs);
    word kind=c5_hardware(&s->session,&obs->f,&s->pending);
    if (kind==BROKEN) return refuse(s,ENDPOINT);
    s->armed=1;
    return OK_LINK;
}

word c5_link_commit(struct link *s,struct evidence *obs,struct reply *out,
                    const volatile struct lease *lease)
{
    clear_bytes(out,sizeof *out);
    if (s->invalid || !s->armed) return refuse(s,NOT_PENDING);
    s->armed=0;
    word why=timed_read(s,obs,lease,s->before.f.sampled,0);
    if (why) return refuse(s,why);
    /* The cold pair has fewer queries and no decoder. Keep half the
     * polling interval in reserve before accepting any test session.
     * This is a lab admission margin, not a measured C5 timing bound. */
    if (s->before.f.q.op==OFFER &&
        s->checked_us-s->before.f.sampled*1000>TICK*500) return refuse(s,TOO_LATE);
    ms now=obs->f.now;
    if (now<s->before.f.now || obs->f.sampled<s->before.f.sampled ||
        now-s->before.f.sampled>TICK ||
        (s->before.f.q.op<=READY && now-obs->f.q.target.origin>=MAX_AGE_MS) ||
        (s->session.cleanup && now-s->session.cleanup>=CLEANUP_MS) ||
        s->checked_us/1000-s->session.started>=REPLY_MS) return refuse(s,TOO_LATE);
    obs->f.now=s->before.f.now;
    obs->f.sampled=s->before.f.sampled;
    if (!matches(&s->before,obs,sizeof *obs)) return refuse(s,RACE);
    s->verified_ms=s->before.f.sampled;
    s->verified_revision=s->input_revision;
    s->verified_version=s->version;
    copy_bytes(s->prior_input,obs->f.dsp,sizeof s->prior_input);
    if (issue(s)) return refuse(s,WRITE_FAILED);
    why=check_lease(s,obs,lease,s->before.f.sampled);
    if (why) return refuse(s,why);
    if (s->checked_us/1000-s->session.started>=REPLY_MS) return refuse(s,TOO_LATE);
    s->seq++;
    copy_bytes(out,&s->pending,sizeof *out);
    clear_bytes(&s->pending,sizeof s->pending);
    return OK_LINK;
}

#ifdef C5_TIMEOUT_LAB
#include "timeout_guard.h"
/* Only the last committed checkpoint may continue. Never copy a task
 * interrupted between its prepare and commit. The recovery CPU is
 * restricted to PEER_LOST, cannot return a proof, and never renews time. */
word c5_takeover(struct link *s,const struct alarm *a,const volatile struct lease *old,
                 const volatile struct lease *next)
{
    struct port *p=&s->session;
    const struct reservation *r=&a->r;
    if (a->state!=TRIPPED || !r->decoder || r->conditions!=ALL_GUARDS || old->enabled ||
        next==old || !next->enabled || old->generation!=r->generation ||
        old->version!=r->version || next->generation!=r->generation ||
        next->version!=r->version || s->invalid || s->armed || !s->seq ||
        s->generation!=r->generation || s->version!=r->version ||
        !matches(&p->owner,&r->owner,sizeof p->owner) ||
        p->serial+1!=r->serial || p->expected<=READY || p->held!=HOLD ||
        p->fault || p->local || p->gain!=r->gain || p->controller!=r->controller ||
        p->bin!=r->bin || (p->decoder && p->decoder!=r->decoder) ||
        (p->cleanup && p->cleanup*1000!=r->cleanup_us) ||
        next->clock_us<a->last_us ||
        next->clock_us-(r->cleanup_us?r->cleanup_us:a->last_us)>=CLEANUP_MS*1000)
        return refuse(s,LEASE_LOST);
    p->local=1;
    p->bound=0;
    p->decoder=r->decoder;
    if (!p->cleanup) p->cleanup=(r->cleanup_us?r->cleanup_us:a->last_us)/1000;
    s->verified_revision=0;
    /* This pinned, one-way call precedes every standby DSP interaction. */
    lab_audio.mute(1);
    return OK_LINK;
}
#endif
