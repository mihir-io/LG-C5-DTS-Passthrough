// SPDX-License-Identifier: GPL-2.0-only
/* One session for C5 admission, compressed routing, status and recovery.
 * The driver owns "link" and the wall clock. No identity, mute or ownership
 * can be established by a stream packet. Never unmute or restart here.
 * loss_link.c includes the private driver adapter and standby path. */
#include "loss_link.c"
#include "peer_guard.c"
#include "build/silent.h"

enum verdict { NO_SESSION=0, PROCEED, REVOKE, CHECKED_STOP, UNKNOWN_STOP };
enum why { VALID=0, UNBOUND, LEASE, TOO_OLD, WRONG_OWNER, NOT_READY, BAD_SAMPLE,
           LOST_SOURCE, TERMINAL, STALE_CALLBACK, FINISHED };
struct trial {
    struct session core;
    struct binding owner;
    word generation, version, decoder, seq, revoked, cause, hint, done;
    ms last_us, cut_us;
    struct report status;
    word observed, frames, es_in, irq;
    struct state peer;
};
struct decision {
    struct plan plan;
    struct request cleanup;
    word verdict, cause, candidate;
};
_Static_assert(sizeof(struct trial)<=288 && sizeof(struct decision)==88 &&
               __builtin_offsetof(struct decision,verdict)==72,"guard ABI");

static int attached(void) {
    return lab_audio.mute_read && lab_audio.mute_write && lab_audio.route_read &&
        lab_audio.route_write && lab_audio.stop_read && lab_audio.stop_write &&
        lab_audio.query && lab_audio.property && lab_audio.mute;
}
static word finish(struct decision *out,word v,word cause) {
    out->cause=cause;
    return out->verdict=v;
}
static word cut(struct trial *t,struct decision *out,ms now,word cause) {
    clear_bytes(out,sizeof *out);
    if (!t->revoked) {
        t->revoked=1;
        t->cause=cause;
        t->core.phase=CLOSED;
        t->cut_us=now;
    }
    out->plan.action=RESTORE;
    if (!t->owner.origin) return finish(out,NO_SESSION,t->cause);
    if (t->done || now<t->cut_us || now-t->cut_us>=CLEANUP_MS*1000)
        return finish(out,UNKNOWN_STOP,t->cause);
    // The source must stop immediately on REVOKE. This request goes only
    // to the same local adapter. It cannot specify a decoder or an unmute.
    out->cleanup.target=t->owner;
    out->cleanup.op=PEER_LOST;
    return finish(out,REVOKE,t->cause);
}

static word inspect_bound(const struct link *s,const volatile struct lease *l,
                          const struct trial *t,ms now) {
    const struct port *p=&s->session;
    const struct frame *f=&s->before.f;
    if (!attached() || !s->seq || !p->serial || s->before.caps!=ALL_CAPS)
        return UNBOUND;
    if (!l->enabled || !l->version || !l->generation || l->version!=s->version ||
        l->generation!=s->generation || s->vetoes!=l->loss_count || s->invalid ||
        s->armed || p->fault || p->local || p->step) return LEASE;
    if (t->owner.origin && (t->generation!=s->generation || t->version!=s->version ||
        !matches(&t->owner,&p->owner,sizeof t->owner))) return WRONG_OWNER;
    if (!p->owner.origin || p->owner.origin>now/1000 || now<t->last_us ||
        now<s->checked_us || f->sampled>now/1000 || now-f->sampled*1000>=TICK*1000 ||
        now/1000-p->owner.origin>=WINDOW_MS) return TOO_OLD;
    if (p->held!=HOLD || f->mutes!=HOLD || f->external!=EXTERNAL ||
        p->serial!=f->serial || f->error || !matches(&p->owner,&f->seen,sizeof p->owner))
        return NOT_READY;
    return VALID;
}

/* Reserve cleanup before waiting for even the first decoder request. */
word c5_dts_bind(struct trial *t,const struct link *s,const volatile struct lease *l,
                 struct decision *out) {
    ms now=l->clock_us;
    clear_bytes(out,sizeof *out);
    if (t->owner.origin || t->revoked || t->done) return cut(t,out,now,NOT_READY);
    word why=inspect_bound(s,l,t,now);
    if (why) return cut(t,out,now,why);
    const struct port *p=&s->session;
    if (p->expected!=HANDOFF || p->decoder || p->live ||
        s->before.f.q.op!=READY || s->before.f.topology!=QUIET ||
        now/1000-p->owner.origin>=MAX_AGE_MS)
        return cut(t,out,now,NOT_READY);
    t->owner=p->owner;
    t->generation=s->generation;
    t->version=s->version;
    t->last_us=now;
    out->plan.action=HOLD_MUTED;
    return finish(out,PROCEED,VALID);
}

/* A locally scheduled loss check does not wait for a decoder or DSP event.
 * Facts must come from the trusted local monitor, never directly off the wire.
 * A missing source, timer expiry or lost lease takes the very same stop path.
 * Calls are serialized by the owner. This routine performs no driver I/O. */
word c5_dts_peer(struct trial *t,const struct link *s,const volatile struct lease *l,
                 const struct fact *f,struct decision *out) {
    clear_bytes(out,sizeof *out);
    ms now=l->clock_us;
    if (!f || t->revoked || !t->owner.origin) return cut(t,out,now,LOST_SOURCE);
    if (f->event==DISCONNECT) return cut(t,out,now,LOST_SOURCE);
    word why=inspect_bound(s,l,t,now);
    if (why) return cut(t,out,now,why);
    if (f->event!=TICK_CLOCK && (f->epoch!=t->owner.epoch ||
        f->generation!=t->generation || !t->decoder || f->decoder!=t->decoder ||
        s->session.decoder!=t->decoder)) return cut(t,out,now,WRONG_OWNER);
    if (t->peer.phase==UNUSED && f->event==TICK_CLOCK) {
        if (now-t->last_us>=TICK*1000) return cut(t,out,now,TOO_OLD);
    } else if (c5_peer_clock(&t->peer,now,f)!=WATCHING) {
        return cut(t,out,now,LOST_SOURCE);
    }
    out->plan.action=HOLD_MUTED;
    return finish(out,PROCEED,VALID);
}

/* Called only after the two-read adapter has committed READY. A separate
 * call precedes the decoder request, the routing decision, the handoff,
 * each progress sample and the output callback. The source-loss caller
 * passes NULL and never needs another event from the audio driver. */
word c5_dts_guard(struct trial *t,const struct link *s,const volatile struct lease *l,
                  const struct telemetry *in,struct decision *out) {
    clear_bytes(out,sizeof *out);
    ms now=l->clock_us;
    // The driver's own fallback request re-enters its output selector.
    // Pass only that fenced release through, without rearming DTS,
    // treating it as source progress, or starting a second recovery.
    if (t->revoked && !t->done && in && in->v.event==OUTPUT &&
        s->session.local && s->session.expected==RELEASE_OUTPUT &&
        s->pending.io==ROUTE_CTL92 && s->pending.uid==92 &&
        s->before.f.q.op==PEER_LOST && s->before.f.topology==FENCED &&
        matches(&t->owner,&s->session.owner,sizeof t->owner) &&
        t->owner.epoch==in->v.epoch && in->sink==t->owner.sink &&
        t->owner.adec==in->v.adec && t->decoder==in->v.decoder_uid &&
        t->owner.uid==in->v.dsp_uid && t->generation==s->generation &&
        t->version==s->version && now>=t->cut_us && now-t->cut_us<CLEANUP_MS*1000) {
        out->plan.action=STOCK;
        return finish(out,NO_SESSION,FINISHED);
    }
    if (!in || t->revoked) {
        t->hint=0;
        return cut(t,out,now,LOST_SOURCE);
    }
    word why=inspect_bound(s,l,t,now);
    if (why) return cut(t,out,now,why);
    const struct port *p=&s->session;
    const struct binding *b=&p->owner;
    if (!t->owner.origin) return cut(t,out,now,NOT_READY);
    t->last_us=now;
    struct sample v=in->v;
    if (in->output!=3 || in->sink!=b->sink || v.epoch!=b->epoch ||
        v.adec!=b->adec || v.dsp_uid!=b->uid ||
        (v.decoder_uid && (v.decoder_uid==p->bin || v.decoder_uid==b->uid ||
         v.decoder_uid==p->gain || v.decoder_uid==p->controller || v.decoder_uid==b->sink ||
         v.decoder_uid==p->bypass)) ||
        (t->decoder && v.decoder_uid!=t->decoder))
        return cut(t,out,now,WRONG_OWNER);
    if (in->observed<b->origin || in->observed>now/1000 ||
        now-in->observed*1000>=TICK*1000 || in->sequence!=t->seq+1 ||
        !matches(in->burst,silent,sizeof silent)) return cut(t,out,now,BAD_SAMPLE);
    v.clock_ms=(word)(now/1000-b->origin);
    v.observed_ms=(word)(in->observed-b->origin);
    if (v.observed_ms<t->observed || v.source_frames<t->frames ||
        v.es_in<t->es_in || v.irq<t->irq)
        return cut(t,out,now,BAD_SAMPLE);
    t->observed=v.observed_ms;
    t->frames=v.source_frames;
    t->es_in=v.es_in;
    t->irq=v.irq;
    if (v.event==DECODER || v.event==OUTPUT) {
        if (p->expected!=HANDOFF || p->live || p->decoder ||
            now/1000-b->origin>=MAX_AGE_MS) return cut(t,out,now,NOT_READY);
    } else if (p->expected!=CHECK_ACTIVE || !t->decoder || p->decoder!=t->decoder ||
               p->live!=(v.event!=GRAPH)) return cut(t,out,now,NOT_READY);
    if (v.event>=GRAPH) {
        const struct fact tick={.event=TICK_CLOCK};
        if (!t->peer.samples || !t->peer.answered ||
            c5_peer_clock(&t->peer,now,&tick)!=WATCHING)
            return cut(t,out,now,LOST_SOURCE);
        const word observed[]={v.dsp_codec,v.dsp_mode,v.data_drop_mode,
                               v.output_drop,v.dsp_started,v.drop};
        if (s->before.f.decoder!=v.decoder_uid || s->before.f.topology ||
            !matches(s->before.f.dsp,observed,sizeof observed))
            return cut(t,out,now,BAD_SAMPLE);
    }
    word last=t->seq;
    t->seq=in->sequence;
    if (v.event==STATUS) {
        if (in->size!=16 || !c5_active_path(&t->core,&v))
            return cut(t,out,now,STALE_CALLBACK);
        struct context c={3,b->epoch,b->adec,b->uid,t->decoder,in->sink,b->sink,
                         v.flags,t->seq,last,v.observed_ms,v.clock_ms};
        word d=c5_report(&t->core,&c,in->status,in->size,&t->status);
        if (d==WAIT_MUTED) out->plan.action=HOLD_MUTED;
        else {
            t->hint=(t->status.finding==DTS_CORE_CANDIDATE && t->core.candidate);
            return cut(t,out,now,TERMINAL);
        }
    } else {
        if (in->size || v.event>PROGRESS) return cut(t,out,now,BAD_SAMPLE);
        word a=c5_step(&t->core,&v,&out->plan,in->burst,sizeof in->burst);
        if (a==REQUEST_BYPASS) t->decoder=v.decoder_uid;
        if (a==RESTORE || a==STOCK) {
            t->hint=(out->plan.reason==CORE_OBSERVED && t->core.candidate);
            return cut(t,out,now,TERMINAL);
        }
    }
    // Revalidate the local lease after parsing and before returning a plan.
    now=l->clock_us;
    why=inspect_bound(s,l,t,now);
    if (why || now-in->observed*1000>=TICK*1000) return cut(t,out,now,why?why:TOO_OLD);
    t->last_us=now;
    return finish(out,PROCEED,VALID);
}

/* This function runs in the same local owner as c5_link_commit. It only
 * accepts that adapter's final readback. A remote reply cannot close a trial. */
word c5_dts_stopped(struct trial *t,const struct link *s,const volatile struct lease *l,
                    struct decision *out) {
    clear_bytes(out,sizeof *out);
    const struct port *p=&s->session;
    const struct frame *f=&s->before.f;
    const word cold_input[]={0,0,2,1,0,1},fallback_route[]={2,1,0,0,1};
    ms now=l->clock_us;
    if (t->done) return finish(out,UNKNOWN_STOP,FINISHED);
    t->done=1;
    if (!t->revoked || !t->owner.origin || !p->local || !p->cleanup || p->expected ||
        p->step || s->invalid || s->armed || p->fault || !l->enabled ||
        l->generation!=t->generation || l->version!=t->version ||
        s->generation!=t->generation || s->version!=t->version || s->vetoes!=l->loss_count ||
        !matches(&t->owner,&p->owner,sizeof t->owner) ||
        f->q.op!=PEER_LOST || f->error || f->serial!=p->serial ||
        f->topology!=(FENCED|QUIET) || f->mutes!=HOLD || p->held!=HOLD ||
        f->external!=EXTERNAL || (t->decoder && f->decoder!=t->decoder) ||
        !matches(f->dsp,cold_input,sizeof cold_input) ||
        !matches(f->route,fallback_route,sizeof fallback_route) ||
        now<t->cut_us || now-t->cut_us>=CLEANUP_MS*1000 ||
        f->sampled>now/1000 || now-f->sampled*1000>=TICK*1000 ||
        now<s->checked_us || f->sampled<t->cut_us/1000)
        return finish(out,UNKNOWN_STOP,TERMINAL);
    out->candidate=t->hint && t->cause==TERMINAL;
    return finish(out,CHECKED_STOP,FINISHED);
}
