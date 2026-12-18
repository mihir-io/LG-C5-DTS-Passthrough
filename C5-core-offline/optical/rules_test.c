// SPDX-License-Identifier: GPL-2.0-only
/* Standalone test for the optical policy. No device access. */
#include <assert.h>
#include "earc_probe.h"

int main(void)
{
    for (unsigned int slot=0; slot<4; slot++)
        for (unsigned int mask=0; mask<256; mask++)
            for (unsigned int codec=0; codec<64; codec++)
                for (unsigned int flags=0; flags<4; flags++) {
                    unsigned int open=flags & 1, started=flags >> 1;
                    int expected=slot<2 && mask==2 && codec==48 && open && started;
                    assert(earc_session_policy_match(slot,mask,codec,open,started)==expected);
                    assert(!earc_app_policy_match(slot,mask,slot+1));
                }

    for (unsigned int slot=0; slot<2; slot++)
        for (unsigned int out=0; out<8; out++)
            for (unsigned int event=0; event<16; event++)
                for (unsigned int prior=0; prior<4; prior++)
                    for (unsigned int codec=0; codec<64; codec++) {
                        ed_u32 codecs[2]={51,51};
                        ed_u8 started[2]={1,1};
                        codecs[slot]=codec;
                        int wanted=slot==prior && out==2 && codec==48 && event==5;
                        assert(earc_hd_accept_decoder(event,out,prior,codecs,started)==(wanted?(int)slot:-1));
                        started[slot]=0;
                        assert(earc_hd_accept_decoder(event,out,prior,codecs,started)==-1);
                    }
    assert(earc_input_property(4,48000,0,0)==5);
    assert(earc_input_property(4,192000,0,0)==0);
    assert(earc_input_property(202,192000,0,0)==0);
    assert(earc_input_property(4,48000,0,2)==2);
    assert(earc_input_property(4,48000,1,1)==1);
    assert(earc_input_start_match(0,48,1,1));
    assert(!earc_input_start_match(0,51,1,1));
    assert(!earc_input_unmute(1,0,1,0,51,1,1));
    assert(!earc_input_unmute(1,0,1,1,48,1,1));
    return 0;
}
