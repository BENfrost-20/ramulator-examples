#ifndef MEMORY_BENCHMARK_ORACLE_H
#define MEMORY_BENCHMARK_ORACLE_H

#include <stddef.h>
#include "memory_benchmark.h"

#define GUARD_WORDS 16

static const char *const names[MEM_MODE_COUNT] = {
    "repeat", "chase", "stride", "word-write", "byte-write", "mixed", "read4"
};

static uint32_t next_random(uint32_t *state)
{
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    return *state = x;
}

static void init_buffer(uint32_t *buffer, uint32_t words, uint32_t seed, uint32_t mode)
{
    for (size_t i = 0; i < (size_t)words + 2 * GUARD_WORDS; ++i)
        buffer[i] = next_random(&seed);

    if (mode == MEM_CHASE) {
        /* An odd step visits every word of the power-of-two ring. */
        const uint32_t step = (next_random(&seed) & (words - 1)) | 1u;
        for (uint32_t i = 0; i < words; ++i)
            buffer[GUARD_WORDS + i] = (i + step) % words;
    }
}

static uint32_t oracle(uint32_t *data, uint32_t words, uint32_t operations,
                       uint32_t stride, uint32_t seed, uint32_t mode)
{
    const uint32_t span = mode == MEM_MIXED ? words / 2 :
                          mode == MEM_READ4 ? words / 4 : words;
    const uint32_t start = seed % span;
    const uint32_t step = mode == MEM_CHASE ? data[0] : stride;
    uint32_t checksum = seed;

    for (uint32_t i = 0; i < operations; ++i) {
        const uint32_t index = (uint32_t)((start + (uint64_t)i * stride) % span);
        const uint32_t value = seed ^ (i * UINT32_C(2654435769));
        switch (mode) {
        case MEM_REPEAT_READ:
            checksum += data[start];
            break;
        case MEM_CHASE:
            checksum += (uint32_t)((start + ((uint64_t)i + 1) * step) % words);
            break;
        case MEM_STRIDE_READ:
            checksum += data[index];
            break;
        case MEM_WORD_WRITE:
            data[index] = value;
            checksum += value;
            break;
        case MEM_BYTE_WRITE: {
            const uint32_t shift = 8 * (i % 4);
            const uint32_t byte = (value >> shift) & 0xffu;
            data[index] = (data[index] & ~(UINT32_C(255) << shift)) | (byte << shift);
            checksum += byte;
            break;
        }
        case MEM_MIXED:
            checksum += data[index];
            data[span + index] = value;
            break;
        case MEM_READ4:
            for (uint32_t bank = 0; bank < 4; ++bank)
                checksum += data[bank * span + index];
            break;
        }
    }
    return checksum;
}

#endif
