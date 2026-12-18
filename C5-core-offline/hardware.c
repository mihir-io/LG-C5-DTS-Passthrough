// SPDX-License-Identifier: GPL-2.0-only
/* Offline C5 audio endpoint. A single, serial, value-only interface.
 * The test CPU can emit only these typed requests to a private audio
 * emulator. No file access, real device driver or unmute operation. */
#include "hardware.h"
static const unsigned char kernel[20]={
    0x51,0x6a,0xfa,0x55,0xcb,0x3c,0x61,0xad,0x6c,0x07,
    0x5d,0x28,0x84,0x39,0xdf,0x65,0x73,0xad,0x26,0x7e
};
static const word fallback[]={2,1,0,0,1};
static const word cold[]={0,0,2,1,0,1};
static const word handoff[]={0,1,1,1,0,1};
static const word primed[]={5,1,1,1,0,1};
static const word running[]={5,1,1,0,1,0};
static const word dropped[]={5,1,1,0,1,1};
static const word halted[]={5,1,1,0,0,1};
static const word neutral[]={0,1,1,0,0,1};
static const word released[]={0,1,2,1,0,1};

static int same(const struct binding *a, const struct binding *b)
{
    return a->origin==b->origin && a->magic==b->magic && a->epoch==b->epoch &&
           a->adec==b->adec && a->uid==b->uid && a->sink==b->sink &&
           !a->reserved && !b->reserved;
}
static int eq(const word *a, const word *b, word count)
{
    for (word i=0;i<count;i++) if (a[i]!=b[i]) return 0;
    return 1;
}

static word prefix(const word *v)
{
    if (eq(v,handoff,6)) return 1;
    if (eq(v,primed,6)) return 2;
    if (eq(v,halted,6)) return 3;
    if (eq(v,dropped,6)) return 4;
    return eq(v,running,6) ? 5 : 0;
}

static word command(struct port *s,struct reply *r,word kind,word uid,word value)
{
    ++s->step;
    r->uid=uid;
    r->value[0]=value;
    return r->io=kind;
}
static word broken(struct port *s,struct reply *r)
{
    s->fault=1;
    return r->io=BROKEN;
}

/* Admission check at the simulated mute boundary. A readback alone cannot
 * prevent a competing release between polls. This routine is not registered
 * with any real driver. Keep the hold through the final muted handoff. */
word c5_release_allowed(const struct port *s,word uid)
{
    if (!s->serial) return 1;
    return uid && uid!=s->owner.sink && uid!=s->controller && uid!=s->gain;
}

word c5_hardware(struct port *s,const struct frame *f,struct reply *r)
{
    const struct binding *b=&f->q.target;
    word op=f->q.op, t=f->topology;
    word local=op==PEER_LOST || op==HEARTBEAT;
    /* Clear stale proofs, including padding, before evaluating a new read. */
    for (word i=0;i<sizeof *r;++i) ((volatile unsigned char *)r)[i]=0;
    if (!op || op>HEARTBEAT || s->fault || f->error || !f->serial || f->serial!=s->serial+1 ||
        b->magic!=MAGIC || !b->epoch || !b->uid || !b->sink || b->uid==b->sink ||
        b->adec>1 || !b->origin || f->now<b->origin || f->sampled<b->origin ||
        f->sampled>f->now || f->now-f->sampled>TICK || f->sampled<s->time ||
        !same(b,&f->seen) || f->mutes>HOLD ||
        (t & ~(QUIET|FENCED)) || !eq(f->route,fallback,5)) return broken(s,r);
    for (word i=0;i<20;i++) if (kernel[i]!=f->build[i]) return broken(s,r);
    if (f->external!=EXTERNAL && !(local && f->external==(EXTERNAL & ~NO_STOCK_CALLBACK)))
        return broken(s,r);
    if (!s->serial) {
        if (op!=OFFER || f->q.decoder || f->decoder || f->now-b->origin>=MAX_AGE_MS ||
            !f->gain || !f->bypass || !f->controller || !f->bin ||
            f->gain==f->bypass || f->controller==b->sink || f->bin==b->uid ||
            ((f->mutes&HAL)!=0 && (f->mutes&HAL)!=HAL) ||
            ((f->mutes&OUT_MUTES)!=0 && (f->mutes&OUT_MUTES)!=OUT_MUTES))
            return broken(s,r);
        s->owner=*b;
        s->gain=f->gain; s->controller=f->controller;
        s->bypass=f->bypass; s->bin=f->bin;
        s->prior_mutes=s->held=f->mutes;
        s->expected=OFFER;
    }
    if (!same(b,&s->owner) || f->gain!=s->gain || f->controller!=s->controller ||
        f->bypass!=s->bypass || f->bin!=s->bin ||
        (f->decoder && (f->decoder==b->uid || f->decoder==b->sink || f->decoder==f->bin)) ||
        (s->decoder && s->decoder!=f->decoder) ||
        (f->q.decoder && f->q.decoder!=f->decoder)) return broken(s,r);
    if (s->local && !local) return broken(s,r);
    if (local) {
        if (!s->serial || s->expected<=READY || f->q.decoder) return broken(s,r);
        /* Local recovery does not depend on another controller message.
         * Never publish a success proof for an interrupted observation. */
        if (op==PEER_LOST || f->now-b->origin>=WINDOW_MS || f->now-s->time>TICK ||
            f->mutes!=HOLD || f->external!=EXTERNAL) s->local=1;
        if (s->local) {
            op=s->expected>=HANDOFF?FENCE_HOLD:s->expected;
            if (!s->cleanup) s->cleanup=f->now;
            if (f->now-s->cleanup>=CLEANUP_MS) return broken(s,r);
        } else op=CHECK_ACTIVE;
    }
    s->time=f->now;
    s->serial=f->serial;
    if ((f->mutes&s->held)!=s->held) {
        if (!s->local || s->step || (s->attempted & ~f->mutes)) return broken(s,r);
        /* At most one corrective mute per layer, only on the same instance.
         * No fresh release authority and no completion claim on drift. */
        word bit=(f->mutes&HAL)!=HAL?HAL:(f->mutes&OUT_MUTES)!=OUT_MUTES?OUT_MUTES:
                 !(f->mutes&GAIN_IN)?GAIN_IN:GAIN_OUT;
        s->attempted|=bit;
        r->uid=bit==HAL?b->sink:bit==OUT_MUTES?81:s->gain;
        r->value[0]=bit==OUT_MUTES?0x20:1;
        r->value[1]=bit==OUT_MUTES;
        return r->io=bit==HAL?HOLD_HAL:bit==OUT_MUTES?MUTE_CTL81:
                     bit==GAIN_IN?MUTE_GAIN_IN:MUTE_GAIN_OUT;
    }
    if (!s->step) {
        if (op!=s->expected && !(op==FENCE_HOLD &&
             (s->expected==CHECK_ACTIVE || s->expected==HANDOFF))) return broken(s,r);
        s->started=f->now;
        s->pending=op;
        s->bound=f->q.decoder;
        if (op==FENCE_HOLD && !s->cleanup) s->cleanup=f->now;
    }
    if (op!=s->pending || f->q.decoder!=s->bound ||
        f->now-s->started>=REPLY_MS || (s->cleanup && f->now-s->cleanup>=CLEANUP_MS) ||
        (op<=READY && (f->now-b->origin>=MAX_AGE_MS || f->decoder ||
                       t!=QUIET || !eq(f->dsp,cold,6))) ||
        (op>=HANDOFF && f->now-b->origin>=WINDOW_MS)) return broken(s,r);

    if (op==OFFER) {
        /* One HAL shadow and two bank stores represent a single request.
         * The link checks separate virtual peripheral evidence as well. */
        if (s->step==0) { s->held|=HAL; return command(s,r,HOLD_HAL,b->sink,1); }
        if (s->step==1) {
            s->held|=OUT_MUTES;
            r->value[1]=1;
            return command(s,r,MUTE_CTL81,81,0x20);
        }
        if (s->step==2) { s->held|=GAIN_IN; return command(s,r,MUTE_GAIN_IN,s->gain,1); }
        if (s->step==3) { s->held|=GAIN_OUT; return command(s,r,MUTE_GAIN_OUT,s->gain,1); }
    }
    if (f->mutes!=HOLD) return broken(s,r);
    if (op==HANDOFF || op==CHECK_ACTIVE) {
        if (!f->decoder || t || !eq(f->dsp,op==HANDOFF?handoff:running,6)) return broken(s,r);
        s->decoder=f->decoder;
        if (op==CHECK_ACTIVE) s->live=1;
    }
    if (op==FENCE_HOLD) {
        if (!s->step) {
            s->decoder=f->decoder;
            s->stage=prefix(f->dsp);
            return command(s,r,SEAL,b->sink,1);
        }
        if (!(t&FENCED) || (s->decoder && (t!=FENCED || !s->stage ||
            prefix(f->dsp)!=s->stage || (s->live && s->stage!=5)))) return broken(s,r);
    }
    if (op>=DROP_INPUT && op<=VERIFY_STOP) {
        if (!(t&FENCED) || (s->decoder && op<=RESTORE_HANDOFF && t!=FENCED))
            return broken(s,r);
        /* A guard can disappear before decoder allocation. No decoder
         * means only an already verified, entirely cold path is safe. */
        if (!s->decoder) {
            if (t!=(FENCED|QUIET) || !eq(f->dsp,cold,6)) return broken(s,r);
        } else if (op==DROP_INPUT) {
            if (prefix(f->dsp)!=s->stage) return broken(s,r);
            if (s->stage==5) {
                s->stage=4;
                return command(s,r,INPUT_DROP,b->uid,1);
            }
        } else if (op==HALT_INPUT) {
            if (prefix(f->dsp)!=s->stage) return broken(s,r);
            if (s->stage==4) {
                s->stage=3;
                return command(s,r,INPUT_HALT,b->uid,0);
            }
        } else if (op==RESTORE_HANDOFF) {
            if (!s->step && prefix(f->dsp)!=s->stage) return broken(s,r);
            if (!s->step && s->stage>=2) return command(s,r,CODEC_ZERO,b->uid,0);
            if (s->step==1 && s->stage==3) {
                if (!eq(f->dsp,neutral,6)) return broken(s,r);
                return command(s,r,DROP_DATA,b->uid,1);
            }
            if (!eq(f->dsp,handoff,6)) return broken(s,r);
        } else if (op==RELEASE_OUTPUT) {
            if (!s->step) {
                if (t!=FENCED || !eq(f->dsp,handoff,6)) return broken(s,r);
                for (word j=0;j<5;j++) r->value[j]=f->route[j];
                return command(s,r,ROUTE_CTL92,92,f->route[0]);
            }
            if (t!=(FENCED|OUTPUT_DISCONNECTED) || !eq(f->dsp,released,6))
                return broken(s,r);
        } else if (op==STOP_DECODER) {
            if (!s->step) {
                if (t!=(FENCED|OUTPUT_DISCONNECTED) || !eq(f->dsp,released,6))
                    return broken(s,r);
                return command(s,r,STOP_CTL22,22,b->adec);
            }
            if (t!=(FENCED|QUIET)) return broken(s,r);
            if (s->step==1 && eq(f->dsp,released,6)) return command(s,r,MODE_ZERO,b->uid,0);
            if (!eq(f->dsp,cold,6)) return broken(s,r);
        } else if (t!=(FENCED|QUIET) || !eq(f->dsp,cold,6)) return broken(s,r);
    }
    s->step=0;
    s->expected=op==READY?HANDOFF:op>=HANDOFF?CHECK_ACTIVE:op==VERIFY_STOP?0:op+1;
    if (s->local) return r->io=op==VERIFY_STOP?LOCAL_QUIET:CONTINUE_LOCAL;
    r->p.echo=f->q;
    r->p.observed=f->sampled;
    for (word i=0;i<20;i++) r->p.build[i]=kernel[i];
    r->p.health=f->external|MUTED|RENDERER_HELD|t;
    r->p.actual_decoder=f->decoder;
    r->p.codec=f->dsp[0]; r->p.mode=f->dsp[1]; r->p.data_drop_mode=f->dsp[2];
    r->p.output_drop=f->dsp[3]; r->p.started=f->dsp[4]; r->p.drop=f->dsp[5];
    for (word i=0;i<5;i++) r->p.route[i]=f->route[i];
    return COMPLETE;
}
