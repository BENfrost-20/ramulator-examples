#pragma once
#include <cstdint>
#include <stdexcept>
#include <vector>
// Copied unchanged from the existing HACC oracle into the build include directory.
#include "oracle.h"

struct Workload {
    static constexpr std::uint64_t base = 4096;
    static constexpr unsigned guards = 64;
    std::vector<std::uint8_t> bytes, expected;
    std::uint32_t checksum = 0;
    Workload(bool benchmark, unsigned words, unsigned operations, unsigned stride,
             std::uint32_t seed, unsigned mode, unsigned n) {
        const auto count = benchmark ? words : n;
        bytes.assign((count + 2 * guards) * 4, 0xa5);
        std::vector<std::uint32_t> input(count + 32);
        if (benchmark) init_buffer(input.data(), words, seed, mode);
        for (unsigned i = 0; i < count; ++i) {
            auto value = benchmark ? input[i + 16] : 7u * i + 3u;
            for (unsigned lane = 0; lane < 4; ++lane)
                bytes[4 * (guards + i) + lane] = value >> (lane * 8);
        }
        expected = bytes;
        std::vector<std::uint32_t> result(count);
        for (unsigned i = 0; i < count; ++i)
            result[i] = benchmark ? input[i + 16] : ((7u * i + 3u) ^ 0x13579bdfu) + i;
        if (benchmark) checksum = oracle(result.data(), words, operations, stride, seed, mode);
        for (unsigned i = 0; i < count; ++i)
            for (unsigned lane = 0; lane < 4; ++lane)
                expected[4 * (guards + i) + lane] = result[i] >> (lane * 8);
    }
};
