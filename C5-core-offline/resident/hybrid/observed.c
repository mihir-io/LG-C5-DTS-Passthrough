// SPDX-License-Identifier: GPL-2.0-only
/* Anonymized scalar output records. Repeated log reads can include the
 * same event. Counts preserve the corpus, not the number of audio locks. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include "../c5_output.h"
#include "abi.h"

struct observation {
    uint32_t event, output;
    int matched;
    uint32_t codec0;
    uint8_t started0;
    uint32_t codec1;
    uint8_t started1;
    int accepted_slot;
    unsigned occurrences;
};

static const struct observation samples[] = {
    {0, 2, 0, 1, 1, 1, 0, -1, 2},
    {0, 2, 0, 48, 1, 1, 0, -1, 16},
    {0, 2, 0, 51, 1, 1, 0, -1, 8},
    {0, 2, 1, 48, 0, 51, 1, -1, 5},
    {0, 3, -1, 48, 0, 1, 0, -1, 1},
    {0, 3, -1, 48, 0, 1, 1, -1, 2},
    {0, 3, -1, 51, 0, 1, 0, -1, 1},
    {0, 3, -1, 51, 0, 1, 1, -1, 1},
    {0, 3, 0, 1, 1, 1, 0, -1, 26},
    {0, 3, 0, 21, 0, 1, 0, -1, 4},
    {0, 3, 0, 48, 0, 0, 0, -1, 2},
    {0, 3, 0, 48, 0, 1, 0, -1, 105},
    {0, 3, 0, 48, 0, 1, 1, -1, 31},
    {0, 3, 0, 48, 1, 1, 0, -1, 2},
    {0, 3, 0, 51, 0, 0, 0, -1, 3},
    {0, 3, 0, 51, 0, 1, 0, -1, 83},
    {0, 3, 0, 51, 0, 1, 1, -1, 14},
    {0, 3, 1, 1, 0, 51, 0, -1, 3},
    {0, 3, 1, 48, 0, 1, 1, -1, 2},
    {0, 3, 1, 48, 0, 48, 0, -1, 3},
    {0, 3, 1, 48, 0, 51, 0, -1, 2},
    {4, 3, 0, 21, 1, 1, 0, -1, 4},
    {5, 2, 0, 48, 1, 1, 0, 0, 7},
    {5, 3, 0, 48, 1, 0, 0, 0, 2},
    {5, 3, 0, 48, 1, 1, 0, 0, 154},
    {5, 3, 1, 0, 0, 48, 1, 1, 1},
    {5, 3, 1, 1, 0, 48, 1, 1, 2},
    {7, 3, 0, 51, 1, 0, 0, 0, 2},
    {7, 3, 0, 51, 1, 1, 0, 0, 135},
    {7, 3, 1, 0, 0, 51, 1, 1, 1},
    {7, 3, 1, 1, 0, 51, 1, 1, 7},
    {7, 3, 1, 48, 0, 51, 1, 1, 8},
};

enum { CASES = sizeof(samples) / sizeof(samples[0]), WORKERS = 4, PASSES = 256 };
_Static_assert(CASES == 32, "recorded status corpus");

/* The old log recorded the last slot but lost its transport tag. Check
 * both possibilities. A recorded decision may be compatible with both.
 * Never silently assign the missing tag using the desired answer. */
static unsigned possibilities(const struct observation *s)
{
    const ed_u32 codec[] = {s->codec0, s->codec1};
    const ed_u8 started[] = {s->started0, s->started1};
    const uint32_t first = s->matched < 0 ? 2u : (uint32_t)s->matched;
    const uint32_t second = s->matched < 0 ? 3u : 4u + (uint32_t)s->matched;
    unsigned possible = 0;
    for (unsigned j = 0; j < 2; ++j) {
        uint32_t route = j == 0 ? first : second;
        int c = c5_output_status(s->event, s->output, route, codec, started);
        int rust = c5_audio_v1_status(s->event, s->output, route, codec[0], codec[1],
                                     started[0], started[1]);
        if (c != rust)
            return 0;
        possible += (c == s->accepted_slot);
    }
    return possible;
}

struct worker {
    unsigned shift;
    unsigned completed;
};

static void *run(void *arg)
{
    struct worker *w = arg;
    for (unsigned j = 0; j < PASSES; ++j) {
        for (unsigned i = 0; i < CASES; ++i) {
            if (!possibilities(&samples[(i + w->shift + j) % CASES]))
                return NULL;
            ++w->completed;
        }
    }
    return arg;
}

int main(void)
{
    unsigned total = 0, accepted = 0, ambiguous = 0;
    for (unsigned i = 0; i < CASES; ++i) {
        const struct observation *s = &samples[i];
        unsigned options = possibilities(s);
        if (!options) {
            fprintf(stderr, "status disagreement at row %u\n", i);
            return EXIT_FAILURE;
        }
        total += s->occurrences;
        if (s->accepted_slot >= 0)
            accepted += s->occurrences;
        ambiguous += (options == 2);
    }
    printf("observed %d distinct, %u occurrences, %u accepted, %u ambiguous rows\n",
           CASES, total, accepted, ambiguous);
    if (total != 639 || accepted != 319 || ambiguous != 22)
        return EXIT_FAILURE;
    pthread_t ids[WORKERS];
    struct worker workers[WORKERS] = {0};
    for (unsigned i = 0; i < WORKERS; ++i) {
        workers[i].shift = i;
        if (pthread_create(&ids[i], NULL, run, &workers[i]) != 0)
            return EXIT_FAILURE;
    }
    for (unsigned i = 0; i < WORKERS; ++i) {
        void *result = NULL;
        if (pthread_join(ids[i], &result) != 0 || result != &workers[i]
            || workers[i].completed != CASES * PASSES)
            return EXIT_FAILURE;
    }
    printf("%d workers, %d paired status comparisons\n", WORKERS, 2 * WORKERS * CASES * PASSES);
    return EXIT_SUCCESS;
}
