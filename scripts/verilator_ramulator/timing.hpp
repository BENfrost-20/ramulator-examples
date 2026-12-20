#pragma once
#include <cmath>
#include <cstdint>
#include <functional>
#include <limits>
#include <memory>
#include <stdexcept>
#include "ramulator/base/factory.h"
#include "ramulator/bambu/legacy_config.h"
#include "ramulator/frontend/i_frontend.h"

// Same factory API and ps recovery as the pinned MDPI driver; no ideal fallback.
class Timing {
    std::unique_ptr<Ramulator::IFrontEnd> frontend;
    std::unique_ptr<Ramulator::IMemorySystem> memory;
    std::uint64_t phase = 0;
public:
    std::uint64_t ticks = 0, now_fs = 0, cycle_fs, dram_fs;
    static std::uint64_t fs(long double ns) {
        const auto value = std::round(ns * 1000000.L);
        if (!std::isfinite(value) || value < 1 || value > std::numeric_limits<std::int64_t>::max())
            throw std::runtime_error("Invalid femtosecond clock period");
        return static_cast<std::uint64_t>(value);
    }
    Timing(const char* config, long double period_ns) {
        auto native = Ramulator::Bambu::native_configuration(YAML::LoadFile(config));
        if (native["frontend"]["impl"].as<std::string>() != "External")
            throw std::runtime_error("Ramulator requires the External frontend");
        native["frontend"]["clock_ratio"] = 1;
        native["memory_system"]["clock_ratio"] = 1;
        const auto factory = Ramulator::Bambu::factory_configuration(native);
        frontend.reset(Ramulator::Factory::create_frontend(factory));
        memory.reset(Ramulator::Factory::create_memory_system(factory));
        if (!frontend || !memory || memory->get_tx_bytes() <= 0)
            throw std::runtime_error("Ramulator factory initialization failed");
        frontend->connect_memory_system(memory.get());
        memory->connect_frontend(frontend.get());
        const auto tck = memory->get_tCK();
        if (!std::isfinite(tck) || tck <= 0) throw std::runtime_error("Invalid DRAM tCK");
        dram_fs = fs(std::round(static_cast<long double>(tck) * 1000.L) / 1000.L);
        cycle_fs = fs(period_ns);
        if (frontend->get_clock_ratio() != 1 || memory->get_clock_ratio() != 1)
            throw std::runtime_error("Ramulator clock_ratio must be one");
    }
    template<class Service> void advance(Service service) {
        // Bounded integer phase; adding the cycle in chunks avoids overflow.
        auto remaining = cycle_fs;
        while (remaining >= dram_fs - phase) {
            const auto delta = dram_fs - phase;
            remaining -= delta;
            now_fs += delta;
            phase = 0;
            ++ticks;
            memory->tick();
            service(); // Native TB: advance DRAM, collect callbacks, then issue requests.
        }
        phase += remaining; now_fs += remaining;
    }
    bool read(std::uint64_t address, int bytes, std::function<void(Ramulator::Request&)> callback) {
        return frontend->receive_external_requests(Ramulator::Request::Type::Read, address, 0,
                                                   std::move(callback), bytes);
    }
    bool write(std::uint64_t address, int bytes) {
        return frontend->receive_external_requests(Ramulator::Request::Type::Write, address, 0, {}, bytes);
    }
};
