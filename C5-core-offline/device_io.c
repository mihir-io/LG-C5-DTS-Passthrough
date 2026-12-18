// SPDX-License-Identifier: GPL-2.0-only
#define _GNU_SOURCE
#include <time.h>
#include <sys/socket.h>
#include "device.h"

int local_pair(int fd)
{
    int v;
    socklen_t n=sizeof v;
    return !getsockopt(fd,SOL_SOCKET,SO_DOMAIN,&v,&n) && n==sizeof v && v==AF_UNIX &&
           !getsockopt(fd,SOL_SOCKET,SO_TYPE,&v,&n) && n==sizeof v && v==SOCK_SEQPACKET;
}

ms clock_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_BOOTTIME,&ts) || ts.tv_sec<0 ||
        ts.tv_sec>INT64_MAX/1000 || ts.tv_nsec<0 || ts.tv_nsec>=1000000000)
        return 0;
    return (ms)ts.tv_sec*1000 + ts.tv_nsec/1000000;
}

int get_packet(int fd, void *buf, unsigned size)
{
    return recv(fd,buf,size,MSG_DONTWAIT|MSG_TRUNC)==(ssize_t)size;
}

int put_packet(int fd, const void *buf, unsigned size)
{
    return send(fd,buf,size,MSG_DONTWAIT|MSG_NOSIGNAL)==(ssize_t)size;
}

/* A scheduling delay or suspend must not grant a late renewal. Never wait
 * for the controller during recovery. Interrupted waits fail closed. */
int wait_packet(struct pollfd *fds, unsigned count, ms limit, ms *now)
{
    if (!*now || *now>=limit) return -1;
    int n=poll(fds,count,limit-*now>TICK ? TICK : (int)(limit-*now));
    ms next=clock_ms();
    if (n<0 || next<*now || next>=limit) return -1;
    *now=next;
    return n;
}

int valid(const struct binding *b, ms now)
{
    return b->magic==MAGIC && b->epoch && b->adec<=1 && b->uid &&
           b->sink && b->sink!=b->uid && !b->reserved && b->origin &&
           b->origin<=now && now-b->origin<=MAX_AGE_MS;
}
