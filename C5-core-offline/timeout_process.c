// SPDX-License-Identifier: GPL-2.0-only
/* One guarded transaction for the Linux process comparison. No player,
 * devices, file paths or network. A source permit expires even if this
 * process is suspended. The only possible terminal command is to stop. */
#define _GNU_SOURCE
#include <time.h>
#include <unistd.h>
#include "timeout_guard.h"

static ms micros(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_BOOTTIME,&t) || t.tv_sec<0 || t.tv_sec>INT64_MAX/1000000)
        return 0;
    return (ms)t.tv_sec*1000000+t.tv_nsec/1000;
}

struct permit { ms issued, expires; word serial, epoch; };
struct cutoff { ms observed, expires; word serial, state; };

int main(void)
{
    struct alarm a={0};
    struct reservation r={0};
    struct pollfd f={OWNER_FD,POLLIN,0};
    if (!local_pair(OWNER_FD) || !local_pair(FEED_FD) || !local_pair(RECOVERY_FD))
        return DECLINED;
    word ready=1;
    if (!put_packet(OWNER_FD,&ready,sizeof ready) || poll(&f,1,500)!=1 ||
        f.revents!=POLLIN || !get_packet(OWNER_FD,&r,sizeof r) || !r.decoder) return DECLINED;
    ms now=micros();
    word state=c5_alarm(&a,&r,now,PIN);
    if (state==WAITING) {
        struct permit offer={now,a.due_us,r.serial,r.owner.epoch};
        if (!put_packet(FEED_FD,&offer,sizeof offer))
            state=c5_alarm(&a,&r,micros(),LOST_WORKER);
    }
    while (state==WAITING) {
        now=micros();
        state=c5_alarm(&a,&r,now,POLL_TIMER);
        if (state!=WAITING) break;
        ms remaining=a.due_us-now;
        struct timespec t={0,(long)remaining*1000};
        int n=ppoll(&f,1,&t,0);
        if (n==0) continue;
        /* A hangup, malformed message or late completion cannot renew. */
        struct reservation finish;
        if (n!=1 || f.revents!=POLLIN || !get_packet(OWNER_FD,&finish,sizeof finish))
            state=c5_alarm(&a,&r,micros(),LOST_WORKER);
        else state=c5_alarm(&a,&finish,micros(),FINISH_PAIR);
    }
    close(FEED_FD);
    struct cutoff result={micros(),a.due_us,r.serial,state};
    if (!put_packet(RECOVERY_FD,&result,sizeof result)) return UNRESOLVED;
    return state==IDLE_HELD?0:UNRESOLVED;
}
