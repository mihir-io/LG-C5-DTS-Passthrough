// SPDX-License-Identifier: GPL-2.0-only
/* Recovery supervisor. Controller (fd 3) and observer (fd 4) have no access
 * to the private safety endpoint (fd 5). No message can request unmute,
 * start a decoder, change an EDID or select a new codec. */
#include <string.h>
#include "device.h"

static const unsigned char build[20]={
    0x51,0x6a,0xfa,0x55,0xcb,0x3c,0x61,0xad,0x6c,0x07,
    0x5d,0x28,0x84,0x39,0xdf,0x65,0x73,0xad,0x26,0x7e
};
static const word fallback[5]={2,1,0,0,1};

static int proof_ok(const struct proof *p, const struct request *q, ms since, ms now)
{
    word op=q->op;
    if (memcmp(&p->echo,q,sizeof *q) || memcmp(p->build,build,sizeof build) ||
        p->observed<since || p->observed>now || now-p->observed>REPLY_MS ||
        (p->health&REQUIRED)!=REQUIRED || (p->health&~ALL_BITS) ||
        (q->decoder && p->actual_decoder!=q->decoder) ||
        (p->actual_decoder && (p->actual_decoder==q->target.uid ||
                               p->actual_decoder==q->target.sink))) return 0;
    if (op<=RESERVE && p->actual_decoder) return 0;
    if (op>=FENCE_HOLD && !(p->health&FENCED)) return 0;
    if (op>=DROP_INPUT && p->drop!=1) return 0;
    if (op>=HALT_INPUT && p->started!=0) return 0;
    if (op<=RESERVE || op>=RESTORE_HANDOFF) {
        /* The stopped source baseline, temporary ES handoff and driver
         * teardown are different. Route release itself changes drop mode. */
        word mode=(q->decoder && (op==RESTORE_HANDOFF || op==RELEASE_OUTPUT)) ? 1 : 0;
        word ddm=q->decoder && op==RESTORE_HANDOFF ? 1 : 2;
        if (p->codec!=0 || p->mode!=mode || p->data_drop_mode!=ddm ||
            p->output_drop!=1 || p->started!=0 || p->drop!=1) return 0;
    }
    if (op<=RESERVE || op>=RELEASE_OUTPUT) {
        if (!(p->health&OUTPUT_DISCONNECTED) ||
            memcmp(p->route,fallback,sizeof fallback)) return 0;
    }
    if (op<=RESERVE || op>=STOP_DECODER) {
        if (!(p->health&DECODER_STOPPED) || !(p->health&INPUT_ONLY)) return 0;
    }
    return 1;
}

static int reply(int fd, void *buf, unsigned size, ms limit, ms *now)
{
    struct pollfd f={fd,POLLIN,0};
    int count;
    do count=wait_packet(&f,1,limit,now); while (!count);
    return count==1 && f.revents==POLLIN && get_packet(fd,buf,size);
}

static int exchange(struct request *q, ms *now, ms end)
{
    struct proof p;
    ms since=*now, until=since+REPLY_MS;
    if (since>=end || !put_packet(RECOVERY_FD,q,sizeof *q) ||
        !reply(RECOVERY_FD,&p,sizeof p,until<end?until:end,now) ||
        !proof_ok(&p,q,since,*now)) return 0;
    /* Only the endpoint with the original reservation can supply the
     * decoder if the observer died before reporting the allocation. */
    if (q->op==FENCE_HOLD) q->decoder=p.actual_decoder;
    return p.actual_decoder==q->decoder;
}

static int monitor(struct request *q, ms *now, struct notice *captured)
{
    struct pollfd fds[]={{OWNER_FD,POLLIN,0},{FEED_FD,POLLIN,0},{RECOVERY_FD,POLLIN,0}};
    ms end=q->target.origin+WINDOW_MS, gap=q->target.origin+MAX_GAP_MS+1;
    ms previous=q->target.origin;
    word last=0;
    for (;;) {
        int n=wait_packet(fds,3,end<gap?end:gap,now);
        if (n<0 || fds[0].revents || fds[2].revents) return 0;
        if (!n) continue;
        struct notice msg;
        /* A terminal datagram and peer closure may be visible together. */
        if (!(fds[1].revents&POLLIN) || (fds[1].revents&~(POLLIN|POLLHUP)) ||
            !get_packet(FEED_FD,&msg,sizeof msg) ||
            memcmp(&msg.target,&q->target,sizeof msg.target) ||
            msg.when<previous || msg.when>*now || *now-msg.when>MAX_AGE_MS ||
            !msg.decoder || msg.decoder==q->target.uid || msg.decoder==q->target.sink ||
            (q->decoder && q->decoder!=msg.decoder) || msg.sequence<=last) return 0;
        if (msg.kind!=ADVANCE && msg.kind!=CORE_CANDIDATE) return 0;
        q->decoder=msg.decoder;
        if (msg.kind==CORE_CANDIDATE) {
            ms elapsed=*now-q->target.origin;
            if (msg.format!=5 || msg.channels!=2 || msg.hz!=48000 || msg.acmod>7 ||
                msg.sequence<5 || msg.event_sequence<4 || msg.event_sequence>msg.sequence ||
                msg.sequence-msg.event_sequence>1 ||
                msg.event_ms>elapsed || msg.progress_ms>elapsed ||
                elapsed-msg.event_ms>MAX_AGE_MS || elapsed-msg.progress_ms>MAX_AGE_MS ||
                (msg.event_sequence==msg.sequence ?
                 (!last || msg.progress_ms>msg.event_ms) : (last || msg.event_ms>msg.progress_ms)))
                return 0;
            *captured=msg;
            return 1;
        }
        if (fds[1].revents&POLLHUP) return 0;
        previous=msg.when;
        last=msg.sequence;
        gap=previous+MAX_GAP_MS+1;
    }
}

int main(void)
{
    if (!local_pair(OWNER_FD) || !local_pair(FEED_FD) || !local_pair(RECOVERY_FD))
        return DECLINED;
    struct proof offer;
    ms now=clock_ms(), start=now;
    if (!reply(RECOVERY_FD,&offer,sizeof offer,start+MAX_AGE_MS,&now) ||
        !valid(&offer.echo.target,now)) return DECLINED;
    struct request q={offer.echo.target,OFFER,0};
    if (!proof_ok(&offer,&q,q.target.origin,now)) return DECLINED;
    ms setup=q.target.origin+MAX_AGE_MS;
    q.op=RESERVE;
    struct notice hello;
    if (!exchange(&q,&now,setup) || !put_packet(FEED_FD,&q.target,sizeof q.target) ||
        !reply(FEED_FD,&hello,sizeof hello,setup,&now) ||
        memcmp(&hello.target,&q.target,sizeof q.target) || hello.kind!=LISTENING ||
        hello.when<q.target.origin || hello.when>now || hello.decoder ||
        hello.sequence || hello.event_sequence || hello.event_ms || hello.progress_ms)
        return DECLINED;
    struct pollfd fds[]={{OWNER_FD,POLLIN,0},{FEED_FD,POLLIN,0},{RECOVERY_FD,POLLIN,0}};
    if (poll(fds,3,0)!=0) return DECLINED;
    ms prepared=clock_ms();
    if (prepared<now || prepared>=setup || !valid(&q.target,prepared)) return DECLINED;
    now=prepared;
    q.op=READY;
    if (!put_packet(RECOVERY_FD,&q,sizeof q)) return DECLINED;
    struct notice captured={0};
    int candidate=monitor(&q,&now,&captured);
    ms recovery=clock_ms();
    /* Even when the clock fails, issue the immediate fence. No further
     * writes or success claim without bounded readbacks. */
    if (!recovery || recovery<now) {
        q.op=FENCE_HOLD;
        put_packet(RECOVERY_FD,&q,sizeof q);
        return UNRESOLVED;
    }
    now=recovery;
    for (q.op=FENCE_HOLD;q.op<=VERIFY_STOP;++q.op)
        if (!exchange(&q,&now,recovery+CLEANUP_MS)) return UNRESOLVED;
    /* One diagnostic sent back only after readback. Never wait on its reader. */
    if (candidate && put_packet(OWNER_FD,&captured,sizeof captured))
        return CANDIDATE_STOPPED;
    return STOPPED;
}
