// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include "c5_output.h"

int main(void)
{
    for (unsigned n=0; n<4; n++)
        for (unsigned mask=0; mask<256; mask++)
            for (unsigned c=0; c<64; c++)
                for (unsigned flags=0; flags<4; flags++) {
                    unsigned r = c5_route(n, mask, c, flags&1, flags>>1);
                    unsigned expected = C5_RETIRED;
                    if (n<2 && flags==3) {
                        if (mask==2 && c==48) expected=n+4;
                        if (mask==32 && (c==48 || c==51)) expected=n;
                    }
                    assert(r==expected);
                    assert(c5_slot(r)==(expected==C5_RETIRED?2:n));
                }
    for (unsigned r=0; r<9; r++)
        for (unsigned type=0; type<8; type++)
            for (unsigned ev=0; ev<10; ev++)
                for (unsigned a=0; a<4; a++)
                    for (unsigned b=0; b<4; b++)
                        for (unsigned flags=0; flags<4; flags++) {
                            const unsigned codecs[]={1,48,51,0};
                            ed_u32 c[2]={codecs[a],codecs[b]};
                            ed_u8 live[2]={flags&1,flags>>1};
                            int want=-1;
                            if (r<=2 && type==3)
                                want=earc_hd_accept_decoder(ev,type,r,c,live);
                            if ((r==4 || r==5) && type==2 && ev==5 && live[r-4] && c[r-4]==48)
                                want=(int)r-4;
                            assert(c5_output_status(ev,type,r,c,live)==want);
                            for (unsigned i=0; i<2; i++) {
                                int allow=(r==i && (c[i]==48 || c[i]==51)) || (r==i+4 && c[i]==48);
                                assert(c5_unmute(1,i,1,r,c[i],1,live[i])==(allow && live[i]));
                                assert(!c5_unmute(1,i,1,r,c[i],0,live[i]));
                            }
                        }
    /* Late events from the previous output or another slot must never win. */
    ed_u32 c[2]={48,51};
    ed_u8 on[2]={1,1};
    unsigned hd=c5_route(1,32,51,1,1), optic=c5_route(0,2,48,1,1);
    assert(c5_output_status(7,3,hd,c,on)==1);
    assert(c5_output_status(7,3,optic,c,on)<0);
    assert(c5_output_status(5,2,optic,c,on)==0);
    assert(c5_output_status(5,2,hd,c,on)<0);
    assert(c5_output_status(5,2,~0u,c,on)<0);
    assert(c5_route(~0ull,2,48,1,1)==C5_RETIRED);
    return 0;
}
