// SPDX-License-Identifier: GPL-2.0-only
/* Read-only native attachment for the C5. No source permission, control
 * writes, output changes, trigger operations, sockets or driver loading. */
#define _GNU_SOURCE
#include "dts_guard.c"
#include <stdlib.h>

struct capture {
    word codec[4],start[4],stop[4],mute[14],on,route[5];
    word hdmi[6],gain[2],controller;
};
static ms boot_us(void) {
    struct timespec t;
    return clock_gettime(CLOCK_BOOTTIME,&t)?0:(ms)t.tv_sec*1000000+t.tv_nsec/1000;
}
static int one(struct capture *c){
    struct mixer_value v;
    word *dst[]={c->codec,c->start,c->stop,c->mute,&c->on,c->route};
    control get[]={0,0,lab_audio.stop_read,lab_audio.mute_read,0,lab_audio.route_read};
    for(word i=0;i<6;i++){
        if(get[i]?get[i](0,&v):card_get(i,&v))return -(int)controls[i].n;
        for(word j=0;j<controls[i].count;j++)dst[i][j]=(word)v.values[j];
    }
    for(word i=0;i<6;i++)
        if(lab_audio.query(nodes[0].uid,fields_hdmi[i],&c->hdmi[i]))return -110-(int)i;
    for(word i=0;i<2;i++)
        if(lab_audio.query(nodes[1].uid,fields_gain[i],&c->gain[i]))return -120-(int)i;
    word port=0;
    if(lab_audio.query(nodes[0].uid,"hdmi-port",&port) || port!=3)return -130;
    if(lab_audio.query(nodes[2].uid,"mute-output",&c->controller))return -131;
    return 0;
}
static void array(const char *name,const word *x,word count) {
    printf("\"%s\":[",name);
    for(word i=0;i<count;i++)printf("%s%u",i?",":"",x[i]);
    printf("],");
}
int main(int argc,char **argv) {
    if(argc!=4)return 2;
    for(unsigned j=0;j<3;j++){
        char *end=0;
        unsigned long id=strtoul(argv[j+1],&end,16);
        if(strlen(argv[j+1])!=8 || !end || *end || !id || id>UINT_MAX || node(j,(word)id))return 3;
        for(unsigned k=0;k<j;k++)if(nodes[j].uid==nodes[k].uid)return 4;
    }
    int err=card_init();
    if(err){printf("{\"init_error\":%d}\n",err);return 5;}
    if(lab_audio.mute_write || lab_audio.stop_write || lab_audio.route_write ||
       lab_audio.property || lab_audio.mute || attached())return 6;
    struct capture initial={0};
    word dt[12];
    ms start=boot_us();
    if(!start)return 7;
    for(unsigned i=0;i<12;i++){
        ms then=boot_us();
        if(then<start || then-start>1500000)return 8;
        struct capture c={0};
        err=one(&c);
        if(err){printf("{\"read_error\":%d,\"index\":%u}\n",err,i);return 9;}
        ms now=boot_us();
        if(now<=then || now-then>300000)return 10;
        dt[i]=(word)(now-then);
        if(!i)initial=c;
        if(memcmp(&c,&initial,sizeof c))return 11;
        if (i!=11)usleep(25000);
    }
    close(card);card=-1;
    // An unbound approval must fail even with healthy audio and clock.
    struct trial t={0}; struct link s={0}; struct lease l={.clock_us=boot_us()};
    struct decision answer;
    word code=c5_dts_bind(&t,&s,&l,&answer);
    if(code!=NO_SESSION || answer.cause!=UNBOUND || answer.candidate || answer.cleanup.op)return 12;
    printf("{");
    array("20",initial.codec,4);array("21",initial.start,4);array("22",initial.stop,4);
    array("81",initial.mute,14);array("91",&initial.on,1);array("92",initial.route,5);
    array("input",initial.hdmi,6);array("gain",initial.gain,2);
    array("usec",dt,12);
    printf("\"controller\":%u,\"code\":%u,\"cause\":%u}\n",initial.controller,code,answer.cause);
    return 0;
}
