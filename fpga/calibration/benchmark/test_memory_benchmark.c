#include "memory_benchmark.h"

#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "oracle.h"

static int run_case(uint32_t mode, uint32_t words, uint32_t operations,
                    uint32_t stride, uint32_t seed, int quiet)
{
    const size_t count = (size_t)words + 2 * GUARD_WORDS;
    uint32_t *actual = malloc(count * sizeof(*actual));
    uint32_t *expected = malloc(count * sizeof(*expected));
    if (!actual || !expected) {
        fprintf(stderr, "Cannot allocate the guarded buffers\n");
        free(actual);
        free(expected);
        return 1;
    }

    init_buffer(actual, words, seed, mode);
    memcpy(expected, actual, count * sizeof(*actual));
    const uint32_t observed = memory_benchmark(actual + GUARD_WORDS, words, operations,
                                                stride, seed, mode);
    const uint32_t wanted = oracle(expected + GUARD_WORDS, words, operations,
                                   stride, seed, mode);
    size_t different = 0;
    while (different < count && actual[different] == expected[different])
        ++different;

    int failed = observed != wanted || different != count;
    if (failed) {
        fprintf(stderr, "%s failed: checksum %08" PRIx32 " expected %08" PRIx32 "\n",
                names[mode], observed, wanted);
        if (different != count)
            fprintf(stderr, "First differing word including guards: %zu\n", different);
    } else if (!quiet) {
        const uint64_t reads = mode == MEM_READ4 ? 4 * (uint64_t)operations :
                               (mode == MEM_WORD_WRITE || mode == MEM_BYTE_WRITE) ? 0 : operations;
        const uint64_t writes = (mode == MEM_WORD_WRITE || mode == MEM_BYTE_WRITE ||
                                 mode == MEM_MIXED) ? operations : 0;
        printf("%s,%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu64
               ",%" PRIu64 ",%08" PRIx32 "\n",
               names[mode], words, operations, stride, seed, reads, writes, observed);
    }

    free(expected);
    free(actual);
    return failed;
}

static int parse_u32(const char *value, uint32_t *out)
{
    char *end;
    if (*value < '0' || *value > '9')
        return 0;
    errno = 0;
    unsigned long long parsed = strtoull(value, &end, 0);
    if (errno || *end || parsed > UINT32_MAX)
        return 0;
    *out = (uint32_t)parsed;
    return 1;
}

static int self_test(void)
{
    const struct {
        uint32_t words, operations, stride, seed;
    } cases[] = {
        {4, 0, 0, 1}, {4, 1, 0, 1}, {32, 129, 0, 123},
        {64, 255, 1, 9}, {64, 1024, 16, 0xffffffffu},
        {4096, 32768, 31, 395}, {65536, 65539, 1024, 1748}
    };
    for (uint32_t mode = 0; mode < MEM_MODE_COUNT; ++mode) {
        for (size_t i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i) {
            if (run_case(mode, cases[i].words, cases[i].operations,
                         cases[i].stride, cases[i].seed, 1))
                return 1;
        }
    }

    uint32_t data[4] = {1, 2, 3, 4};
    const uint32_t original[] = {1, 2, 3, 4};
    if (memory_benchmark(data, 3, 1, 1, 1, MEM_WORD_WRITE) ||
        memory_benchmark(data, 4, 1, 4, 1, MEM_WORD_WRITE) ||
        memory_benchmark(data, 4, 1, 2, 1, MEM_MIXED) ||
        memory_benchmark(data, 4, 1, 0, 1, MEM_MODE_COUNT) ||
        memcmp(data, original, sizeof(data)))
        return 1;

    puts("PASS 49 guarded benchmark cases and invalid arguments");
    return 0;
}

int main(int argc, char **argv)
{
    if (CHAR_BIT != 8 || ((const unsigned char *)&(const uint32_t){1})[0] != 1) {
        fprintf(stderr, "The byte-lane oracle requires an 8-bit little-endian host\n");
        return 1;
    }

    if (argc == 2 && !strcmp(argv[1], "--self-test"))
        return self_test();

    uint32_t words = 0, operations = 0, stride = 0, seed = 0;
    uint32_t mode = 0;
    const int all = argc == 6 && !strcmp(argv[1], "all");
    if (argc == 6 && !all) {
        while (mode < MEM_MODE_COUNT && strcmp(argv[1], names[mode]))
            ++mode;
    }
    if (argc != 6 || mode == MEM_MODE_COUNT || !parse_u32(argv[2], &words) ||
        !parse_u32(argv[3], &operations) || !parse_u32(argv[4], &stride) ||
        !parse_u32(argv[5], &seed) || !seed || words < 4 ||
        words > (1u << 24) || (words & (words - 1)) || stride >= words ||
        ((all || mode == MEM_MIXED) && stride >= words / 2)) {
        fprintf(stderr, "Usage: %s --self-test\n"
                "       %s {all|repeat|chase|stride|word-write|byte-write|mixed|read4}"
                " WORDS OPERATIONS STRIDE_WORDS NONZERO_SEED\n", argv[0], argv[0]);
        return 2;
    }

    puts("mode,words,operations,stride_words,seed,logical_reads,logical_writes,checksum");
    if (!all)
        return run_case(mode, words, operations, stride, seed, 0);
    for (mode = 0; mode < MEM_MODE_COUNT; ++mode) {
        if (run_case(mode, words, operations, stride, seed, 0))
            return 1;
    }
    return 0;
}
