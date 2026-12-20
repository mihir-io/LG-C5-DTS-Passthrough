#include "../service/operations.h"
#include <assert.h>
int main(void) {
    for (size_t i=0;i<sizeof operations/sizeof operations[0];i++) {
        const struct operation *op=&operations[i];
        assert(lookup(APP_ID,op->name,"{}")==op);
        assert(lookup(APP_ID " 100",op->name," { } \n")==op);
        assert(!lookup(APP_ID ".other",op->name,"{}"));
        assert(!lookup(APP_ID " ",op->name,"{}"));
        assert(!lookup(NULL,op->name,"{}"));
        assert(!lookup("",op->name,"{}"));
        assert(!lookup(APP_ID,op->name,"{\"path\":\"x\"}"));
        assert(!lookup(APP_ID,op->name,"{}{}"));
        assert(!lookup(APP_ID,op->name,""));
        assert(available(op,true));
        if (op->verb && strcmp(op->verb,"support")) assert(!available(op,false));
    }
    assert(!lookup(APP_ID,"run","{}"));
    assert(!lookup(APP_ID,"setSound","{}"));
    assert(!lookup(APP_ID,"hdmi5Bitstream","{}"));
    assert(!lookup(APP_ID,"soundRead","{\"key\":\"volume\"}"));
    assert(!strcmp(lookup(APP_ID,"soundRead","{}")->arg,"read"));
    const char *settings[]={"outputHdmi","outputOptical","outputSpeakers","digitalPass","digitalAuto","digitalPcm","earcOn","earcOff","hdmi1Bitstream","hdmi1Pcm","hdmi2Bitstream","hdmi2Pcm","hdmi3Bitstream","hdmi3Pcm","hdmi4Bitstream","hdmi4Pcm"};
    for(size_t i=0;i<sizeof settings/sizeof settings[0];i++) {
        const struct operation *item=lookup(APP_ID,settings[i],"{}");
        assert(item && !available(item,false));
        assert(!strcmp(item->verb,"sound") && !strcmp(item->arg,settings[i]));
    }
    assert(!strcmp(lookup(APP_ID,"verboseOff","{}")->arg,"off"));
    assert(!strcmp(lookup(APP_ID,"verboseClear","{}")->arg,"clear"));
    const struct operation *hidden=lookup(APP_ID,"prepareBadges","{}");
    assert(hidden && !strcmp(hidden->verb,"prepare-badges") && !hidden->arg);
    assert(!available(hidden,false));
    assert(!lookup(APP_ID,"prepareBadges","{\"port\":1}"));
    assert(!lookup(APP_ID,"badgeHdmi5","{}"));
    assert(!lookup(APP_ID,"guard-preload","{}"));
    assert(!lookup(APP_ID,"badgeHdmi1","{\"port\":2}"));
    assert(!strcmp(lookup(APP_ID,"badgeHdmi4","{}")->arg,"4"));
    assert(!lookup(APP_ID,"exec","{}"));
    assert(!lookup(APP_ID,"uninstall force","{}"));
    assert(!lookup(APP_ID,"enable","{}"));
    assert(!strcmp(lookup(APP_ID,"firstStream","{}")->arg,"first-stream"));
    assert(!strcmp(lookup(APP_ID,"powerOn","{}")->arg,"power-on"));
}
