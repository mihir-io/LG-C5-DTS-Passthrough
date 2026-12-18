/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef C5_DEVICE_H
#define C5_DEVICE_H
#if __STDC_HOSTED__
#include <poll.h>
#else
struct pollfd;
#endif
#include <stdint.h>
#include "output.h"

/* Private, single-use Linux AF_UNIX/SOCK_SEQPACKET pairs. No paths or network
 * listeners. These are lab records, not an LG service ABI. All fields LE. */
typedef uint64_t ms;
enum { OWNER_FD=3, FEED_FD=4, RECOVERY_FD=5, TICK=20, REPLY_MS=100,
       CLEANUP_MS=700, MAGIC=0x43350002, STATUS=5 };
enum result { STOPPED=0, CANDIDATE_STOPPED=10, DECLINED=20, UNRESOLVED=30 };
enum operation {
    OFFER=1, RESERVE, READY, FENCE_HOLD, DROP_INPUT, HALT_INPUT,
    RESTORE_HANDOFF, RELEASE_OUTPUT, STOP_DECODER, VERIFY_STOP
};
/* A reservation pins exactly one HDMI / ADEC / eARC generation. The
 * decoder uid is allocated later. The endpoint must bind it once, retain
 * this binding through stop, and reject replacement before every action. */
struct binding {
    ms origin;
    word magic, epoch, adec, uid, sink, reserved;
};
struct request {
    struct binding target;
    word op, decoder;
};
enum health {
    PINNED=1, EXCLUSIVE=2, MUTED=4, RENDERER_HELD=8, RECEIVER_CONFIRMED=16,
    NO_STOCK_CALLBACK=32, GLOBAL_OFF=64, FORMAT_UNCHANGED=128,
    SAME_OWNER=256, UNCHANGED_EDID=512, INTERLOCK=1024, REQUIRED=2047,
    FENCED=2048, OUTPUT_DISCONNECTED=4096, DECODER_STOPPED=8192,
    INPUT_ONLY=16384, ALL_BITS=32767
};
struct proof {
    struct request echo;
    ms observed;
    unsigned char build[20];
    word health, actual_decoder;
    word codec, mode, data_drop_mode, output_drop, started, drop;
    word route[5];
};
struct telemetry {
    ms observed;
    word sequence, sink, output, size;
    struct sample v;
    unsigned char status[16], burst[2048];
};
/* No values flow from this record into a route or DSP write. */
struct notice {
    struct binding target;
    ms when;
    word kind, decoder, sequence, format, channels, hz, acmod, event_sequence;
    word event_ms, progress_ms; /* Relative to origin. */
};
enum message { LISTENING=1, ADVANCE, DONE, CORE_CANDIDATE };
_Static_assert(sizeof(struct binding)==32 && sizeof(struct request)==40 &&
               sizeof(struct proof)==120 && sizeof(struct telemetry)==2224 &&
               sizeof(struct notice)==80, "C5 protocol packing");
int local_pair(int fd);
ms clock_ms(void);
int get_packet(int fd, void *buf, unsigned size);
int put_packet(int fd, const void *buf, unsigned size);
int wait_packet(struct pollfd *fds, unsigned count, ms limit, ms *now);
int valid(const struct binding *b, ms now);
#endif
