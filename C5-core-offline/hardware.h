/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef C5_HARDWARE_H
#define C5_HARDWARE_H
#include "device.h"

enum local { HANDOFF=11, CHECK_ACTIVE=12, PEER_LOST=13, HEARTBEAT=14 };
enum io {
    COMPLETE, HOLD_HAL, MUTE_CTL81, MUTE_GAIN_IN, MUTE_GAIN_OUT, SEAL,
    INPUT_DROP, INPUT_HALT, CODEC_ZERO, DROP_DATA, ROUTE_CTL92, STOP_CTL22,
    MODE_ZERO, BROKEN, CONTINUE_LOCAL, LOCAL_QUIET
};
enum {
    HAL=7, OUT_MUTES=56, GAIN_IN=64, GAIN_OUT=128, HOLD=255,
    QUIET=OUTPUT_DISCONNECTED|DECODER_STOPPED|INPUT_ONLY,
    EXTERNAL=REQUIRED & ~(MUTED|RENDERER_HELD),
};
/* Hardware reads must be from a single generation under an independent
 * hold. Missing, stale or unsupported fields invalidate the entire frame.
 * Only the lab currently provides the HAL and interlock observations. */
struct frame {
    struct request q;
    ms now, sampled;
    struct binding seen;
    unsigned char build[20];
    word serial, error, external, topology, mutes;
    word gain, bypass, controller, bin, decoder;
    word dsp[6], route[5];
};
struct reply {
    struct proof p;
    word io, uid, value[5];
};
struct port {
    struct binding owner;
    ms time, started, cleanup;
    word serial, expected, pending, step, fault;
    word gain, bypass, controller, bin, decoder, prior_mutes;
    word bound, held, local, attempted, live, stage;
};
_Static_assert(sizeof(struct frame)==192 && sizeof(struct reply)==152 &&
               sizeof(struct port)<256,"lab ABI");
word c5_hardware(struct port *,const struct frame *,struct reply *);
word c5_release_allowed(const struct port *,word);
#endif
