// SPDX-License-Identifier: GPL-2.0-only
/* Reuse the existing host test unchanged, with the C5 decisions delegated to Rust. */
#include "../c5_output.h"
#include "abi.h"

static int status_snapshot(ed_u32 event, ed_u32 output, ed_u32 route,
                           const ed_u32 codec[2], const ed_u8 started[2])
{
    return c5_audio_v1_status(event, output, route, codec[0], codec[1], started[0], started[1]);
}

#define c5_slot c5_audio_v1_slot
#define c5_route c5_audio_v1_route
#define c5_output_status status_snapshot
#define c5_unmute c5_audio_v1_unmute
#include "../rules_test.c"
