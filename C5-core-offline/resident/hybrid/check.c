// SPDX-License-Identifier: GPL-2.0-only
/* Offline differential test. The pinned C code and Rust object both receive
 * scalar data. No LG service, hardware access or kernel entry point. */
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include "../c5_output.h"
#include "abi.h"

_Static_assert(sizeof(ed_u32) == sizeof(uint32_t), "codec width");
_Static_assert(sizeof(ed_u64) == sizeof(uint64_t), "index width");
_Static_assert(sizeof(ed_u8) == sizeof(uint8_t), "flag width");
_Static_assert(sizeof(int) == sizeof(int32_t), "return width");

enum decision { SLOT, ROUTE, STATUS, UNMUTE, START, PROPERTY, DECISIONS };
static const char *const names[] = {"slot", "route", "status", "unmute", "start", "property"};
static uint64_t count[DECISIONS];

static void compare(enum decision which, int64_t reference, int64_t rust)
{
    count[which]++;
    if (reference != rust) {
        fprintf(stderr, "%s case %" PRIu64 ": C=%" PRId64 " Rust=%" PRId64 "\n",
                names[which], count[which], reference, rust);
        exit(EXIT_FAILURE);
    }
}

#define LEN(a) (sizeof(a) / sizeof((a)[0]))
#define EACH(i, a) for (size_t i = 0; i < LEN(a); ++i)
static const uint64_t wide[] = {0, 1, 2, 3, UINT32_MAX, UINT64_C(1) << 32,
                                (UINT64_C(1) << 32) | 1, UINT64_MAX};
static const uint32_t words[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 0x80000000u, UINT32_MAX};
static const uint8_t flags[] = {0, 1, 2, 255};
static const uint32_t codecs[] = {0, 1, 47, 48, 49, 50, 51, 52, UINT32_MAX};

static void test_routes(void)
{
    EACH(i, words)
        compare(SLOT, c5_slot(words[i]), c5_audio_v1_slot(words[i]));
    EACH(i, wide)
    for (uint32_t mask = 0; mask <= 256; ++mask)
    for (uint32_t codec = 0; codec < 64; ++codec)
    EACH(o, flags)
    EACH(s, flags) {
        uint32_t m = mask == 256 ? UINT32_MAX : mask;
        compare(ROUTE, c5_route(wide[i], m, codec, flags[o], flags[s]),
                c5_audio_v1_route(wide[i], m, codec, flags[o], flags[s]));
    }
}

static void test_status(void)
{
    EACH(r, words)
    for (uint32_t type = 0; type < 9; ++type)
    for (uint32_t ev = 0; ev < 11; ++ev)
    EACH(a, codecs)
    EACH(b, codecs)
    EACH(x, flags)
    EACH(y, flags) {
        ed_u32 pair[] = {codecs[a], codecs[b]};
        ed_u8 running[] = {flags[x], flags[y]};
        uint32_t t = type == 8 ? UINT32_MAX : type;
        uint32_t e = ev == 10 ? UINT32_MAX : ev;
        compare(STATUS, c5_output_status(e, t, words[r], pair, running),
                c5_audio_v1_status(e, t, words[r], pair[0], pair[1], running[0], running[1]));
    }
}

static void test_unmute(void)
{
    EACH(i, wide)
    EACH(p, wide)
    EACH(m, wide)
    EACH(r, words)
    EACH(c, codecs)
    EACH(o, flags)
    EACH(s, flags) {
        compare(UNMUTE,
                c5_unmute(wide[i], wide[p], wide[m], words[r], codecs[c], flags[o], flags[s]),
                c5_audio_v1_unmute(wide[i], wide[p], wide[m], words[r], codecs[c], flags[o], flags[s]));
    }
}

static void test_start(void)
{
    EACH(i, wide)
    EACH(c, codecs)
    EACH(o, flags)
    EACH(k, wide) {
        compare(START, earc_input_start_match(wide[i], codecs[c], flags[o], wide[k]),
                c5_audio_v1_start(wide[i], codecs[c], flags[o], wide[k]));
    }
}

static void test_properties(void)
{
    static const uint32_t rates[] = {0, 32000, 44100, 48000, 96000, 176400,
                                     191999, 192000, 192001, UINT32_MAX};
    static const int modes[] = {INT32_MIN, -1, 0, 1, 2, INT32_MAX};
    static const uint32_t values[] = {0, 1, 2, 5, 6, 8, UINT32_MAX};
    for (uint32_t kind = 0; kind <= 1205; ++kind)
    EACH(f, rates)
    EACH(m, modes)
    EACH(v, values) {
        uint32_t k = kind == 1205 ? UINT32_MAX : kind;
        compare(PROPERTY, earc_input_property(k, rates[f], modes[m], values[v]),
                c5_audio_v1_property(k, rates[f], modes[m], values[v]));
    }
}

int main(void)
{
    test_routes();
    test_status();
    test_unmute();
    test_start();
    test_properties();
    uint64_t total = 0;
    for (int n = 0; n < DECISIONS; ++n) {
        printf("%s %" PRIu64 "\n", names[n], count[n]);
        total += count[n];
    }
    printf("matched %" PRIu64 "\n", total);
    return EXIT_SUCCESS;
}
