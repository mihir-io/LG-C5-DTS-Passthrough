// SPDX-License-Identifier: GPL-2.0-only
/* Standalone C5 watchdog in the offline ARM64 interpreter. No driver I/O.
 * Events are typed local facts, never wire data or remote timestamps. */
#include "device.h"
enum peer_event { BIND=1, QUESTION, ANSWER, SAMPLE, TICK_CLOCK, DISCONNECT,
             TAKE_STOP, VERIFY_QUIET, FAILED_STOP };
enum peer_phase { UNUSED, WATCHING, FENCED_LOCAL, STOPPING, QUIET_HELD, UNKNOWN_HELD };
enum peer_reason { NONE, PEER_LIMIT, LOCAL_LIMIT, SESSION_LIMIT, BAD_PEER, CHANGED,
              CLOCK_ERROR, DISCONNECTED, UNHEALTHY, NOT_ARMED };
enum { HELD_LOCAL=1, OWNER_MATCH=2, INTERLOCK_OK=4, OUTPUT_BLOCKED=8, STABLE=15,
       FREE_CARD=16, FREE_DRIVER=32, EMPTY_QUEUE=64, DRAINED=127, FINAL_READS=128 };
struct state {
    ms start,last,local_due,peer_due,sent[2],cut,until;
    word epoch,generation,decoder,asked,answered,samples,phase,why;
};
struct fact {
    word event,epoch,generation,decoder,sequence,quality;
    ms began;
};
_Static_assert(sizeof(struct state)==96 && sizeof(struct fact)==32,"local clock ABI");
static ms earlier(ms a,ms b){return a<b?a:b;}
static word trip(struct state *s,word why,ms when){
    s->why=why;
    s->cut=when;
    s->until=when+CLEANUP_MS*1000;
    s->phase=(why==CHANGED || why==CLOCK_ERROR || why==NOT_ARMED ||
              why==UNHEALTHY)?UNKNOWN_HELD:FENCED_LOCAL;
    return s->phase;
}
word c5_peer_clock(struct state *s,ms now,const struct fact *f){
    const word event=f->event;
    const ms ttl=TICK*1000;
    if (s->phase==QUIET_HELD || s->phase==UNKNOWN_HELD) return s->phase;
    if (s->phase==UNUSED){
        if (event!=BIND || !now || now>UINT64_MAX-(WINDOW_MS+CLEANUP_MS+100)*1000 ||
            !f->epoch || !f->generation || !f->decoder || f->quality!=DRAINED ||
            f->sequence || f->began!=now) return trip(s,NOT_ARMED,0);
        s->start=s->last=now;
        s->local_due=s->peer_due=now+ttl;
        s->epoch=f->epoch;s->generation=f->generation;s->decoder=f->decoder;
        return s->phase=WATCHING;
    }
    if (now<s->last || now>UINT64_MAX-(CLEANUP_MS+100)*1000)
        return trip(s,CLOCK_ERROR,s->last);
    s->last=now;
    if (s->phase!=WATCHING) {
        // Once fenced, link messages cannot prolong or cancel local cleanup.
        if (now>=s->until || event==FAILED_STOP)return s->phase=UNKNOWN_HELD;
        if (event!=TAKE_STOP && event!=VERIFY_QUIET)return s->phase;
        if (f->epoch!=s->epoch || f->generation!=s->generation || f->decoder!=s->decoder ||
            f->began<s->cut || f->began>now || now-f->began>=ttl || f->sequence)
            return s->phase=UNKNOWN_HELD;
        if (event==TAKE_STOP && s->phase==FENCED_LOCAL && f->quality==DRAINED &&
            s->until-now>ttl)return s->phase=STOPPING;
        if (event==VERIFY_QUIET && s->phase==STOPPING && f->quality==(DRAINED|FINAL_READS))
            return s->phase=QUIET_HELD;
        return s->phase=UNKNOWN_HELD;
    }
    ms end=s->start+WINDOW_MS*1000;
    ms due=earlier(end,earlier(s->local_due,s->peer_due));
    if (now>=due)return trip(s,due==end?SESSION_LIMIT:due==s->peer_due?PEER_LIMIT:LOCAL_LIMIT,due);
    if (event==DISCONNECT)return trip(s,DISCONNECTED,now);
    if (event==TICK_CLOCK)return WATCHING;
    if (f->epoch!=s->epoch || f->generation!=s->generation || f->decoder!=s->decoder)
        return trip(s,CHANGED,now);
    switch(event){
    case QUESTION:
        if (s->asked-s->answered>=2 || f->sequence!=s->asked+1 || f->began!=now ||
            s->asked>=1500)return trip(s,BAD_PEER,now);
        s->sent[s->asked++%2]=now;
        break;
    case ANSWER:
        // Only an authenticated answer to *our own* pending question can
        // renew the peer timer. Incoming peer questions cannot do so.
        if (f->quality!=1 || f->began || s->answered>=s->asked ||
            f->sequence!=s->answered+1 || now>=s->sent[s->answered%2]+ttl)
            return trip(s,BAD_PEER,now);
        s->peer_due=s->sent[s->answered++%2]+ttl;
        break;
    case SAMPLE:
        if (f->quality!=STABLE || f->sequence!=s->samples+1 || f->began>now ||
            f->began<s->local_due-ttl || now-f->began>=ttl)
            return trip(s,UNHEALTHY,now);
        s->local_due=f->began+ttl;
        ++s->samples;
        break;
    default:return trip(s,BAD_PEER,now);
    }
    return WATCHING;
}
