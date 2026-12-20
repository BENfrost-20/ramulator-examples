#pragma once
#include <cstdint>
#include <limits>
#include <stdexcept>

struct Transport {
    std::uint64_t read_forward=0, read_return=0, write_forward=0, write_return=0;
    static std::uint64_t rounded(std::uint64_t fs, std::uint64_t period) {
        if (!period) throw std::runtime_error("Missing DRAM transport period");
        const auto ticks=fs/period+(fs%period!=0);
        if(ticks>std::uint64_t(std::numeric_limits<int>::max()) ||
           ticks>std::uint64_t(std::numeric_limits<std::int64_t>::max())/period)
            throw std::runtime_error("Transport delay exceeds integer TB range");
        return ticks*period;
    }
    Transport quantized(std::uint64_t period) const {
        return {rounded(read_forward,period),rounded(read_return,period),
                rounded(write_forward,period),rounded(write_return,period)};
    }
};
