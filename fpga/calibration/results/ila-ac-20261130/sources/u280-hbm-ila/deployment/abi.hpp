#pragma once
#include <cstdint>
namespace abi {
constexpr unsigned COMMAND = 0;
constexpr unsigned GENERATION = 4;
constexpr unsigned N = 16;
constexpr unsigned BASE0 = 32;
constexpr unsigned CORE_CYCLES = 128;
constexpr unsigned DRAIN_CYCLES = 136;
constexpr unsigned BUSY = 1;
constexpr unsigned CORE_DONE = 2;
constexpr unsigned DRAINED = 4;
constexpr unsigned ERROR = 8;
constexpr unsigned WORDS = 64;
constexpr unsigned OPERATIONS = 68;
constexpr unsigned STRIDE = 72;
constexpr unsigned SEED = 76;
constexpr unsigned MODE = 80;
constexpr unsigned CHECKSUM = 84;
constexpr unsigned SIGNATURE = 88;
constexpr unsigned BENCHMARK_ID = 0x4d424e31;
constexpr unsigned GUARD = 256;
}
