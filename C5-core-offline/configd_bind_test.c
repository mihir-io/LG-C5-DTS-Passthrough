// Linux storage probe. All test files are synthetic, inside private tmpfs mounts.
// Build with cc -O2 -Wall -Wextra -Werror configd_bind_test.c -o bind-test -ldl
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/magic.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <sys/vfs.h>
#include <unistd.h>

// Public GLib ABI, loaded dynamically so we test the exact installed library.
typedef struct _GError { unsigned domain; int code; char *message; } GError;
typedef int (*save_fn)(const char *, const char *, ssize_t, GError **);
static save_fn save;
static void (*free_error)(GError *);
static char root[64];
static int mounted;
static const char file[] = "store/model.json", other[] = "store/other.json";
static const char stock[] = "{\"value\":1}", shadow[] = "{\"value\":2}", changed[] = "{\"value\":3}";

#define REQUIRE(x) do { if (!(x)) { \
    fprintf(stderr, "failed at %d: %s (%s)\n", __LINE__, #x, strerror(errno)); \
    exit(1); \
} } while (0)

static void cleanup(void)
{
    if (chdir("/") || (mounted && umount2(root, MNT_DETACH)) || rmdir(root)) {
        perror("scratch cleanup");
        _Exit(2);
    }
}

static void setup(void)
{
    struct statfs fs;
    umask(0077);
    REQUIRE(unshare(CLONE_NEWNS) == 0);
    REQUIRE(mount(NULL, "/", NULL, MS_PRIVATE | MS_REC, NULL) == 0);
    const char *base = "/tmp";
    if (statfs(base, &fs) || fs.f_type != TMPFS_MAGIC)
        base = "/dev/shm";
    REQUIRE(statfs(base, &fs) == 0 && fs.f_type == TMPFS_MAGIC);
    snprintf(root, sizeof(root), "%s/c5-bind.XXXXXX", base);
    REQUIRE(mkdtemp(root));
    REQUIRE(atexit(cleanup) == 0);
    const unsigned long flags = MS_NODEV | MS_NOSUID | MS_NOEXEC;
    REQUIRE(mount("tmpfs", root, "tmpfs", flags, "mode=0700,size=1m") == 0);
    mounted = 1;
    REQUIRE(chdir(root) == 0);
    REQUIRE(mkdir("store", 0700) == 0 && mkdir("ram", 0700) == 0);
    REQUIRE(mount("tmpfs", "ram", "tmpfs", flags, "mode=0700,size=1m") == 0);
    void *glib = dlopen("libglib-2.0.so.0", RTLD_NOW | RTLD_LOCAL);
    REQUIRE(glib);
    save = (save_fn)dlsym(glib, "g_file_set_contents");
    free_error = (void (*)(GError *))dlsym(glib, "g_error_free");
    const unsigned *major = dlsym(glib, "glib_major_version");
    const unsigned *minor = dlsym(glib, "glib_minor_version");
    const unsigned *micro = dlsym(glib, "glib_micro_version");
    REQUIRE(save && free_error && major && minor && micro);
    printf("GLib %u.%u.%u\n", *major, *minor, *micro);
}

static void seed(const char *path, const char *value)
{
    int fd = open(path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    REQUIRE(fd >= 0);
    REQUIRE(write(fd, value, strlen(value)) == (ssize_t)strlen(value));
    REQUIRE(close(fd) == 0);
}

static void expect_fd(int fd, const char *value)
{
    char bytes[64] = {0};
    REQUIRE(pread(fd, bytes, sizeof(bytes), 0) == (ssize_t)strlen(value));
    REQUIRE(memcmp(bytes, value, strlen(value)) == 0);
}

static void expect(const char *path, const char *value)
{
    int fd = open(path, O_RDONLY);
    REQUIRE(fd >= 0);
    expect_fd(fd, value);
    REQUIRE(close(fd) == 0);
}

// Monitor the directory containing the visible name, including failed saves.
static void trial(const char *label, const char *dir, const char *path, int success)
{
    int fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    REQUIRE(fd >= 0);
    REQUIRE(inotify_add_watch(fd, dir, IN_CREATE | IN_CLOSE_WRITE |
                              IN_MOVED_TO | IN_DELETE) >= 0);
    int ok = save(path, changed, (ssize_t)strlen(changed), NULL);
    int created = 0, written = 0, replaced = 0, removed = 0;
    for (;;) {
        _Alignas(struct inotify_event) char buf[4096];
        ssize_t len = read(fd, buf, sizeof(buf));
        if (len < 0 && errno == EAGAIN) break;
        REQUIRE(len > 0);
        for (ssize_t off = 0; off < len;) {
            const struct inotify_event *ev = (const void *)(buf + off);
            REQUIRE(!(ev->mask & IN_Q_OVERFLOW) && ev->len);
            if (!strncmp(ev->name, "model.json.", 11)) {
                created += !!(ev->mask & IN_CREATE);
                written += !!(ev->mask & IN_CLOSE_WRITE);
                removed += !!(ev->mask & IN_DELETE);
            } else if (!strcmp(ev->name, "model.json")) {
                replaced += !!(ev->mask & IN_MOVED_TO);
            }
            off += sizeof(*ev) + ev->len;
        }
    }
    REQUIRE(close(fd) == 0);
    printf("%s save=%d sibling-created=%d closed-for-write=%d replaced=%d deleted=%d",
           label, ok, created, written, replaced, removed);
    puts("");
    REQUIRE(ok == success && created == 1 && written == 1);
    REQUIRE(replaced == success && removed == !success);
}

static void overlay_trial(void)
{
    REQUIRE(mkdir("view", 0700) == 0 && mkdir("ram/upper", 0700) == 0);
    REQUIRE(mkdir("ram/work", 0700) == 0);
    seed("ram/upper/model.json", shadow);
    REQUIRE(mount("overlay", "view", "overlay", MS_NODEV | MS_NOSUID | MS_NOEXEC,
                  "lowerdir=store,upperdir=ram/upper,workdir=ram/work") == 0);
    expect("view/model.json", shadow);
    expect("view/other.json", stock);
    trial("overlay", "view", "view/model.json", 1);
    REQUIRE(save("view/other.json", changed, strlen(changed), NULL));
    expect("view/model.json", changed);
    expect("view/other.json", changed);
    REQUIRE(umount("view") == 0);
    expect("ram/upper/model.json", changed);
    expect("ram/upper/other.json", changed);
    expect(file, stock);
    expect(other, stock);
    puts("Both writes went to the upper layer. Both lower files retained their originals.");
}

int main(void)
{
    setup();
    seed(file, shadow);
    seed(other, stock);
    trial("control", "store", file, 1);
    expect(file, changed);
    REQUIRE(save(file, stock, strlen(stock), NULL));
    int old = open(file, O_RDONLY);
    REQUIRE(old >= 0);

    seed("ram/model.json", shadow);
    REQUIRE(mount("ram/model.json", file, NULL, MS_BIND, NULL) == 0);
    expect_fd(old, stock);
    expect(file, shadow);
    trial("file-bind", "store", file, 0);
    // The daemon passes NULL. Repeat once with a GError for the actual reason.
    GError *err = NULL;
    REQUIRE(!save(file, changed, strlen(changed), &err) && err);
    printf("file-bind GLib error %d: %s\n", err->code, err->message);
    free_error(err);
    expect(file, shadow);
    expect("ram/model.json", shadow);
    REQUIRE(umount(file) == 0);
    expect(file, stock);

    seed("ram/other.json", stock);
    REQUIRE(mount("ram", "store", NULL, MS_BIND, NULL) == 0);
    expect(file, shadow);
    trial("directory-bind", "store", file, 1);
    REQUIRE(save(other, changed, strlen(changed), NULL));
    expect(file, changed);
    expect(other, changed);
    expect_fd(old, stock);
    REQUIRE(umount("store") == 0);
    expect("ram/model.json", changed);
    expect("ram/other.json", changed);
    expect(file, stock);
    expect(other, stock);
    REQUIRE(close(old) == 0);
    puts("Both directory writes disappeared from view after unmount. Originals intact.");
    overlay_trial();
    return 0;
}
