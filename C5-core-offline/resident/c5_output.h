/* SPDX-License-Identifier: GPL-2.0-only */
/* C5 output decisions, shared between the HDMI audio driver and host tests.
 * The last matched decoder and transport travel together in one word.
 * Keep the original HDMI decoder numbers. Optical never allows provisional
 * status, high-rate audio, or compound speaker/optical masks. */
#ifndef C5_OUTPUT_H
#define C5_OUTPUT_H
#include "earc_probe.h"

#define C5_OPTICAL 2u
#define C5_OPTICAL_MASK 0x02u
#define C5_HDMI_MASK 0x20u
#define C5_OPTICAL_TAG 4u
#define C5_RETIRED 3u

static ed_u32 c5_slot(ed_u32 route)
{
    if (route <= 1) return route;
    if (route == C5_OPTICAL_TAG || route == C5_OPTICAL_TAG + 1) return route - C5_OPTICAL_TAG;
    return EARC_NO_DECODER;
}

static ed_u32 c5_route(ed_u64 index, ed_u32 mask, ed_u32 codec, ed_u8 open, ed_u8 started)
{
    if (earc_session_policy_match(index, mask, codec, open, started))
        return (ed_u32)index;
    if (mask == C5_OPTICAL_MASK && index <= 1 && codec == EARC_CORE_ADEC_CODEC &&
        open == 1 && started == 1)
        return C5_OPTICAL_TAG + (ed_u32)index;
    return C5_RETIRED;
}

static int c5_output_status(ed_u32 event, ed_u32 output, ed_u32 route,
                            const ed_u32 codec[2], const ed_u8 started[2])
{
    ed_u32 slot = c5_slot(route);
    if (route <= 1 || route == EARC_NO_DECODER)
        return earc_hd_accept_decoder(event, output, route, codec, started);
    if (slot <= 1 && output == C5_OPTICAL && event == EARC_CORE_EVENT_CODEC &&
        started[slot] == 1 && codec[slot] == EARC_CORE_ADEC_CODEC)
        return (int)slot;
    return -1;
}

static int c5_unmute(ed_u64 input, ed_u64 port, ed_u64 mute, ed_u32 route,
                     ed_u32 codec, ed_u8 open, ed_u8 started)
{
    if (route > 1 && codec != EARC_CORE_ADEC_CODEC) return 0;
    return earc_input_unmute(input, port, mute, c5_slot(route), codec, open, started);
}
#endif
