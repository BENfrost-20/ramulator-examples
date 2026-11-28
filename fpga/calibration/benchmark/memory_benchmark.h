#ifndef MEMORY_BENCHMARK_H
#define MEMORY_BENCHMARK_H

#include <stdint.h>

enum memory_benchmark_mode {
    MEM_REPEAT_READ,
    MEM_CHASE,
    MEM_STRIDE_READ,
    MEM_WORD_WRITE,
    MEM_BYTE_WRITE,
    MEM_MIXED,
    MEM_READ4,
    MEM_MODE_COUNT
};

/* words is a power of two >= 4. stride is in words and must be less than
 * words, or less than words/2 for mixed traffic. A zero stride is valid.
 * The caller initializes the chase buffer with valid next-word indices.
 * Invalid arguments return zero without accessing memory. */
uint32_t memory_benchmark(volatile uint32_t *data, uint32_t words,
                          uint32_t operations, uint32_t stride,
                          uint32_t seed, uint32_t mode);

#endif
