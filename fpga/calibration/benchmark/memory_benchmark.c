#include "memory_benchmark.h"

static uint32_t pattern(uint32_t seed, uint32_t iteration)
{
    return seed ^ (iteration * UINT32_C(0x9e3779b9));
}

#pragma HLS bus mode = m_axi
#pragma HLS interface port = data mode = bus
uint32_t memory_benchmark(volatile uint32_t *data, uint32_t words,
                          uint32_t operations, uint32_t stride,
                          uint32_t seed, uint32_t mode)
{
    if (words < 4 || (words & (words - 1)) || stride >= words ||
        mode >= MEM_MODE_COUNT || (mode == MEM_MIXED && stride >= words / 2))
        return 0;

    const uint32_t mask = words - 1;
    uint32_t index = seed & mask;
    uint32_t checksum = seed;

    switch (mode) {
    case MEM_REPEAT_READ:
        for (uint32_t i = 0; i < operations; ++i)
            checksum += data[index];
        break;
    case MEM_CHASE:
        for (uint32_t i = 0; i < operations; ++i) {
            index = data[index] & mask;
            checksum += index;
        }
        break;
    case MEM_STRIDE_READ:
        for (uint32_t i = 0; i < operations; ++i) {
            checksum += data[index];
            index = (index + stride) & mask;
        }
        break;
    case MEM_WORD_WRITE:
        for (uint32_t i = 0; i < operations; ++i) {
            const uint32_t value = pattern(seed, i);
            data[index] = value;
            checksum += value;
            index = (index + stride) & mask;
        }
        break;
    case MEM_BYTE_WRITE: {
        volatile unsigned char *bytes = (volatile unsigned char *)data;
        for (uint32_t i = 0; i < operations; ++i) {
            const uint32_t lane = i & 3u;
            const unsigned char value = (unsigned char)(pattern(seed, i) >> (lane * 8u));
            bytes[(uint64_t)index * 4 + lane] = value;
            checksum += value;
            index = (index + stride) & mask;
        }
        break;
    }
    case MEM_MIXED: {
        const uint32_t half = words / 2;
        index &= half - 1;
        for (uint32_t i = 0; i < operations; ++i) {
            checksum += data[index];
            data[half + index] = pattern(seed, i);
            index = (index + stride) & (half - 1);
        }
        break;
    }
    case MEM_READ4: {
        const uint32_t quarter = words / 4;
        uint32_t sums[4] = {0, 0, 0, 0};
        index &= quarter - 1;
        for (uint32_t i = 0; i < operations; ++i) {
            sums[0] += data[index];
            sums[1] += data[quarter + index];
            sums[2] += data[2 * quarter + index];
            sums[3] += data[3 * quarter + index];
            index = (index + stride) & (quarter - 1);
        }
        checksum += sums[0] + sums[1] + sums[2] + sums[3];
        break;
    }
    default:
        return 0;
    }
    return checksum;
}
