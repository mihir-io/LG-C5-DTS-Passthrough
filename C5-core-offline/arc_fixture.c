// SPDX-License-Identifier: GPL-2.0-only
/* Freestanding, offline test entry. Invoke the same pure audio decisions as
 * the pinned driver. No device access, Linux interfaces or module entry. */
#include "inputs/earc-test/target/aud-hal/earc_probe.h"

unsigned arc_fixture(unsigned slot, unsigned mask, unsigned codec,
                     unsigned open, unsigned started, unsigned output,
                     unsigned event, unsigned matched)
{
    ed_u32 codecs[2] = {0, 0};
    ed_u8 running[2] = {0, 0};
    if (slot > 1) return 0;
    codecs[slot] = codec;
    running[slot] = started;
    unsigned route = earc_session_policy_match(slot, mask, codec, open, started);
    int selected = earc_hd_accept_decoder(event, output, matched, codecs, running);
    return route | ((selected == (int)slot) << 1) |
           (earc_hd_name_substitute(event, 6) << 2);
}

unsigned arc_input(unsigned type, unsigned rate, unsigned mode, unsigned value)
{
    return earc_input_property(type, rate, mode, value);
}
