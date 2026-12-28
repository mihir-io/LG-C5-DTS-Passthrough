// C boundary for libluna-service2. Rust owns all persistent changes.
#define _GNU_SOURCE
#include "operations.h"
#include "pair.h"
#include <errno.h>
#include <fcntl.h>
#include <glib.h>
#include <luna-service2/lunaservice.h>
#include <sys/stat.h>
#include <sys/statfs.h>
#include <sys/wait.h>
#include <unistd.h>

#define FAIL(text) "{\"returnValue\":false,\"errorCode\":-1,\"errorText\":\"" text "\"}"
#define DECLINE FAIL("Controller unavailable or release mismatch")
#define OK "{\"returnValue\":true}"
static GMainLoop *loop;
static bool busy;
static gint64 last_call;

struct call {
    LSMessage *message;
    const struct operation *op;
    char *result;
    char endpoint[SYSLOG_ARG_MAX];
};

static bool send_reply(LSMessage *m, const char *body) {
    LSError err;
    LSErrorInit(&err);
    LSMessageRespond(m, body, &err);
    LSErrorFree(&err);
    return true;
}

// Hash each exact executable that may be run, including the installed one
// used for enable. Reinstallation can still use the new package for cleanup.
static bool read_verified(const char *path, const char *hash, char **bytes, gsize *size) {
    struct stat st;
    if (lstat(path, &st) || !S_ISREG(st.st_mode) || st.st_nlink!=1 ||
        st.st_size < 1 || st.st_size > 4000000 ||
        !g_file_get_contents(path,bytes,size,NULL)) return false;
    char *got = g_compute_checksum_for_data(G_CHECKSUM_SHA256,(const guchar *)*bytes,*size);
    bool match = got && !strcmp(hash,got);
    g_free(got);
    return match;
}

static bool create_once(const char *file, const char *bytes, size_t size, mode_t mode) {
    int fd = open(file,O_WRONLY|O_CREAT|O_EXCL|O_CLOEXEC|O_NOFOLLOW,mode);
    if (fd < 0) return false;
    size_t at=0;
    while (at<size) {
        ssize_t n = write(fd,bytes+at,size-at);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        at += (size_t)n;
    }
    if (close(fd)==0 && at==size) return true;
    unlink(file);
    return false;
}

static char *invoke(const struct operation *op,char *endpoint) {
    char *dir=NULL, *program=NULL, *module=NULL, *staged=NULL, *driver=NULL;
    char *app_data=NULL, *driver_data=NULL, *output=NULL, *reply=NULL;
    gsize app_size=0, driver_size=0;
    bool made_app=false, made_driver=false, made_dir=false;
    char tmp[]="/tmp/c5-dts.setup-XXXXXX";
    char *self=g_file_read_link("/proc/self/exe",NULL);
    if (!self) goto done;
    dir=g_path_get_dirname(self);
    program=(!strcmp(op->verb,"enable") || !strcmp(op->verb,"syslog")) ? g_strdup(INSTALLED)
        : g_build_filename(dir,"c5-supervisor",NULL);
    if (!read_verified(program,APP_SHA,&app_data,&app_size)) goto done;
    if (!strcmp(op->verb,"install")) {
        struct statfs disk;
        module=g_build_filename(dir,DRIVER,NULL);
        if (!read_verified(module,DRIVER_SHA,&driver_data,&driver_size) ||
            statfs("/tmp",&disk) || disk.f_type!=0x01021994 ||
            !g_mkdtemp(tmp)) goto done;
        made_dir=true;
        staged=g_build_filename(tmp,"c5-supervisor",NULL);
        driver=g_build_filename(tmp,DRIVER,NULL);
        made_app=create_once(staged,app_data,app_size,0700);
        made_driver=create_once(driver,driver_data,driver_size,0600);
        if (!made_app || !made_driver) goto done;
    }
    // Only fixed operations can reach this point. Do not include PATH
    // search, shell fallback or environment inherited from the requester.
    char *args[]={staged ? staged : program,"--c5-app",(char *)op->verb,needs_endpoint(op)?endpoint:(char *)op->arg,NULL};
    char *env[]={"LANG=C","PATH=/usr/sbin:/usr/bin:/sbin:/bin",NULL};
    int status=0;
    if (!g_spawn_sync("/",args,env,G_SPAWN_STDERR_TO_DEV_NULL,NULL,NULL,
                      &output,NULL,&status,NULL) || !WIFEXITED(status) ||
        !output || strlen(output)>49152) goto done;
    g_strstrip(output);
    if (output[0]!='{' || !g_str_has_suffix(output,"}") || strchr(output,'\n')) goto done;
    // On a refusal Rust returns a bounded, typed reason even on exit 1.
    if (WEXITSTATUS(status)!=0 && !strstr(output,"\"ok\":false")) goto done;
    reply=g_strdup_printf("{\"returnValue\":true,\"data\":%s}",output);
done:
    if (made_driver) unlink(driver);
    if (made_app) unlink(staged);
    if (made_dir) rmdir(tmp);
    g_free(program); g_free(module); g_free(dir); g_free(self);
    g_free(driver); g_free(staged); g_free(app_data); g_free(driver_data); g_free(output);
    return reply;
}

static gboolean complete(gpointer opaque) {
    struct call *c=opaque;
    send_reply(c->message,c->result ? c->result : DECLINE);
    LSMessageUnref(c->message);
    g_free(c->result);
    g_free(c);
    busy=false;
    last_call=g_get_monotonic_time();
    return G_SOURCE_REMOVE;
}
static gpointer process(gpointer opaque) {
    struct call *c=opaque;
    c->result=invoke(c->op,c->endpoint);
    g_idle_add(complete,c);
    return NULL;
}
static gboolean stop(gpointer unused) {
    (void)unused;
    if (!busy) g_main_loop_quit(loop);
    return G_SOURCE_REMOVE;
}
static gboolean expire(gpointer unused) {
    (void)unused;
    if (!busy && g_get_monotonic_time()-last_call>=60*G_USEC_PER_SEC) return stop(NULL);
    return G_SOURCE_CONTINUE;
}
static bool handle(LSHandle *ls, LSMessage *m, void *opaque) {
    (void)ls; (void)opaque;
    const struct operation *op=lookup(LSMessageGetApplicationID(m),
                                      LSMessageGetMethod(m),LSMessageGetPayload(m));
    bool root=geteuid()==0;
    if (!op) return send_reply(m,FAIL("Request denied"));
    if (!available(op,root)) return send_reply(m,FAIL("Homebrew permission required"));
    last_call=g_get_monotonic_time();
    if (!strcmp(op->name,"probe")) return send_reply(m,root ?
        "{\"returnValue\":true,\"root\":true,\"api\":1}" :
        "{\"returnValue\":true,\"root\":false,\"api\":1}");
    if (busy) return send_reply(m,FAIL("Busy"));
    if (!strcmp(op->name,"quit")) {
        if (root) return send_reply(m,OK);
        g_timeout_add(250,stop,NULL);
        return send_reply(m,OK);
    }
    struct call *c=g_new0(struct call,1);
    if (needs_endpoint(op) && !destination(op,LSMessageGetPayload(m),c->endpoint)) {
        g_free(c);
        return send_reply(m,FAIL("Invalid syslog destination"));
    }
    c->message=m; c->op=op;
    LSMessageRef(m);
    busy=true;
    GThread *thread=g_thread_try_new("c5-control",process,c,NULL);
    if (!thread) {
        busy=false; LSMessageUnref(m); g_free(c);
        return send_reply(m,DECLINE);
    }
    g_thread_unref(thread);
    return true;
}
#define METHOD(name, verb, arg) {#name,handle,0},
static LSMethod methods[]={OPERATIONS(METHOD) {NULL,NULL,0}};
int main(void) {
    LSHandle *ls=NULL;
    LSError e;
    LSErrorInit(&e);
    umask(0077);
    loop=g_main_loop_new(NULL,FALSE);
    bool ready=LSRegister(SERVICE_ID,&ls,&e) &&
        LSRegisterCategory(ls,"/",methods,NULL,NULL,&e) && LSGmainAttach(ls,loop,&e);
    if (ready) {
        last_call=g_get_monotonic_time();
        g_timeout_add_seconds(10,expire,NULL);
        g_main_loop_run(loop);
    }
    LSErrorFree(&e);
    if (ls) LSUnregister(ls,NULL);
    g_main_loop_unref(loop);
    return ready ? 0 : 1;
}
