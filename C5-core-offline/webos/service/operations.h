// All methods except destination-specific syslog requests take an empty object.
// The bus sender, operation and argument grammar are checked before dispatch.
#pragma once
#include <stdbool.h>
#include <string.h>
#define APP_ID "org.c5dts.passthrough"
#define SERVICE_ID APP_ID ".service"
#define INSTALLED "/var/lib/webosbrew/c5-launcher/bin/c5-supervisor"
#define DRIVER "earc_route-5.4.ko"

#define OPERATIONS(X) \
    X(probe,       NULL,       NULL) \
    X(quit,        NULL,       NULL) \
    X(status,      "status",   NULL) \
    X(check,       "check",    NULL) \
    X(receipt,     "receipt",  NULL) \
    X(support,     "support",  NULL) \
    X(install,     "install",  NULL) \
    X(enable,      "enable",   NULL) \
    X(bootOn,      "boot-on",  NULL) \
    X(bootOff,     "boot-off", NULL) \
    X(disable,     "disable",  NULL) \
    X(uninstall,   "uninstall",NULL) \
    X(syslogStatus,"syslog",   "status") \
    X(syslogSave,  "syslog",   "save:") \
    X(syslogStart, "syslog",   "start:") \
    X(syslogSwitch,"syslog",   "switch:") \
    X(syslogStop,  "syslog",   "pause") \
    X(syslogTest,  "syslog",   "test:") \
    X(verboseOn,   "verbose",  "on") \
    X(verboseOff,  "verbose",  "off") \
    X(verboseClear,"verbose",  "clear") \
    X(verboseShow, "verbose",  "show") \
    X(prepareBadges, "prepare-badges", NULL) \
    X(badgeHdmi1, "badge", "1") \
    X(badgeHdmi2, "badge", "2") \
    X(badgeHdmi3, "badge", "3") \
    X(badgeHdmi4, "badge", "4") \
    X(soundRead,   "sound",    "read") \
    X(outputHdmi, "sound", "outputHdmi") \
    X(outputOptical, "sound", "outputOptical") \
    X(outputSpeakers, "sound", "outputSpeakers") \
    X(digitalPass, "sound", "digitalPass") \
    X(digitalAuto, "sound", "digitalAuto") \
    X(digitalPcm, "sound", "digitalPcm") \
    X(earcOn, "sound", "earcOn") \
    X(earcOff, "sound", "earcOff") \
    X(hdmi1Bitstream, "sound", "hdmi1Bitstream") \
    X(hdmi1Pcm, "sound", "hdmi1Pcm") \
    X(hdmi2Bitstream, "sound", "hdmi2Bitstream") \
    X(hdmi2Pcm, "sound", "hdmi2Pcm") \
    X(hdmi3Bitstream, "sound", "hdmi3Bitstream") \
    X(hdmi3Pcm, "sound", "hdmi3Pcm") \
    X(hdmi4Bitstream, "sound", "hdmi4Bitstream") \
    X(hdmi4Pcm, "sound", "hdmi4Pcm")

struct operation { const char *name, *verb, *arg; };
#define OP_PUBLIC(name, verb, arg) {#name, verb, arg},
static const struct operation operations[] = { OPERATIONS(OP_PUBLIC) };
#undef OP_PUBLIC

static bool same_app(const char *id) {
    size_t n = sizeof(APP_ID) - 1;
    if (!id || strncmp(id, APP_ID, n) != 0) return false;
    if (!id[n]) return true;
    // webOS may append an instance token to the bus-supplied application ID.
    if (id[n] != ' ' || !id[n+1]) return false;
    for (const unsigned char *p=(const unsigned char *)id+n+1; *p; p++) {
        if (*p < 33 || *p > 126) return false;
    }
    return true;
}
static bool empty_request(const char *s) {
    if (!s || strlen(s) > 32) return false;
    const char *ws=" \t\r\n";
    s += strspn(s,ws);
    if (*s++ != '{') return false;
    s += strspn(s,ws);
    if (*s++ != '}') return false;
    return !s[strspn(s,ws)];
}
// No free-form JSON reaches a process argument. Only one unescaped ASCII
// endpoint value is allowed. Rust independently validates the network range.
#define SYSLOG_ARG_MAX 32
static bool needs_endpoint(const struct operation *op) {
    return op->verb && !strcmp(op->verb,"syslog") && op->arg && strchr(op->arg,':');
}
static bool destination(const struct operation *op,const char *json,char *arg) {
    if (!needs_endpoint(op) || !json || strlen(json)>80) return false;
    const char *ws=" \n\r\t";
    const char *p=json+strspn(json,ws);
    if (*p++!='{') return false;
    p+=strspn(p,ws);
    if (strncmp(p,"\"endpoint\"",10)) return false;
    p+=10;
    p+=strspn(p,ws);
    if (*p++!=':') return false;
    p+=strspn(p,ws);
    if (*p++!='"') return false;
    const char *start=p;
    for(int i=0;i<5;i++) {
        unsigned n=0;
        const char *from=p;
        while (*p>='0' && *p<='9') {
            if (p-from>=(i==4?5:3)) return false;
            n=n*10+(*p++-'0');
        }
        if (p==from || (p-from>1 && *from=='0') ||
            (i==4 ? (n==0 || n>65535) : n>255)) return false;
        if (i<4 && *p++!=(i==3?':':'.')) return false;
    }
    size_t len=(size_t)(p-start), prefix=strlen(op->arg);
    if (prefix+len>=SYSLOG_ARG_MAX || *p++!='"') return false;
    p+=strspn(p,ws);
    if (*p++!='}' || p[strspn(p,ws)]) return false;
    if (arg) {
        memcpy(arg,op->arg,prefix);
        memcpy(arg+prefix,start,len);
        arg[prefix+len]='\0';
    }
    return true;
}
static const struct operation *lookup(const char *id, const char *name, const char *json) {
    if (!same_app(id) || !name || !json) return NULL;
    for (size_t i=0; i<sizeof operations / sizeof operations[0]; i++)
        if (!strcmp(operations[i].name, name)) {
            const struct operation *op=&operations[i];
            bool valid=needs_endpoint(op) ? destination(op,json,NULL) : empty_request(json);
            return valid ? op : NULL;
        }
    return NULL;
}
static bool available(const struct operation *op, bool root) {
    return op && (root || !op->verb || !strcmp(op->verb, "support"));
}
