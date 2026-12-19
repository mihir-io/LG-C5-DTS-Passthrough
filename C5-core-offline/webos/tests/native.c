// Exercise the production checks under QEMU with the actual packaged files.
// No LS2 registration, installation, driver or TV is needed.
#define main service_entry
#include "../service/bridge.c"
#undef main
#include <assert.h>
int main(void) {
    char *data=NULL;
    gsize size=0;
    assert(read_verified("c5-supervisor",APP_SHA,&data,&size) && size>1000);
    g_free(data);
    assert(read_verified(DRIVER,DRIVER_SHA,&data,&size) && size>1000);
    g_free(data);
    assert(!read_verified(DRIVER,APP_SHA,&data,&size));
    g_free(data);
    assert(!lookup("other","disable","{}"));
    assert(!available(lookup(APP_ID,"install","{}"),false));
    assert(lookup(APP_ID,"status","{}"));
    return 0;
}
