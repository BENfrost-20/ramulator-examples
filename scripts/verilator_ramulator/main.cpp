#include "Vfpga_kernel.h"
#include "verilated.h"
#if VM_TRACE
#include "verilated_vcd_c.h"
#endif
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include "abi.hpp"
#include "timing.hpp"
#include "axi_memory.hpp"
#include "workload.hpp"

struct ControlSample {
    bool aw, w, b, ar, r;
    unsigned bresp, rresp;
    std::uint32_t data;
};

class Simulation {
    VerilatedContext context;
    Vfpga_kernel dut{&context};
    Timing timing;
    AxiMemory<Timing> memory;
    std::uint64_t cycles = 0, limit;
#if VM_TRACE
    std::unique_ptr<VerilatedVcdC> wave;
#endif
public:
    Simulation(Workload& workload, long double ns, Transport transport,
               std::uint64_t max_cycles, bool trace)
        : timing(configuration(), ns),
          memory(timing, workload.bytes, Workload::base - 4 * Workload::guards, transport), limit(max_cycles) {
        std::cout << "Ramulator2 successfully initialized; cycle_fs=" << timing.cycle_fs
                  << " dram_fs=" << timing.dram_fs << '\n';
#if VM_TRACE
        if (trace) {
            context.traceEverOn(true); wave.reset(new VerilatedVcdC);
            dut.trace(wave.get(), 99); wave->open("kernel.vcd");
        }
#else
        if (trace) throw std::runtime_error("Simulator was built without trace support");
#endif
        dut.s_axi_control_awvalid = 0; dut.s_axi_control_wvalid = 0;
        dut.s_axi_control_bready = 0; dut.s_axi_control_arvalid = 0; dut.s_axi_control_rready = 0;
        dut.ap_rst_n = 0;
        for (int i = 0; i < 16; ++i) step();
        dut.ap_rst_n = 1;
        for (int i = 0; i < 4; ++i) step();
    }
    ~Simulation() {
        dut.final();
#if VM_TRACE
        if (wave) wave->close();
#endif
    }
    static const char* configuration() {
        auto path = std::getenv("RAMULATOR2_CONFIG");
        if (!path || !*path) throw std::runtime_error("RAMULATOR2_CONFIG must select an explicit YAML");
        return path;
    }
    ControlSample step() {
        if (++cycles > limit || context.gotFinish()) throw std::runtime_error("Accelerator/control timeout");
        dut.ap_clk = 0; memory.drive(dut); dut.eval();
        ControlSample sample{bool(dut.s_axi_control_awvalid && dut.s_axi_control_awready),
                             bool(dut.s_axi_control_wvalid && dut.s_axi_control_wready),
                             bool(dut.s_axi_control_bvalid && dut.s_axi_control_bready),
                             bool(dut.s_axi_control_arvalid && dut.s_axi_control_arready),
                             bool(dut.s_axi_control_rvalid && dut.s_axi_control_rready),
                             dut.s_axi_control_bresp, dut.s_axi_control_rresp, dut.s_axi_control_rdata};
        if (dut.ap_rst_n) memory.sample(dut);
#if VM_TRACE
        if (wave) wave->dump(context.time());
#endif
        context.timeInc(timing.cycle_fs / 2);
        dut.ap_clk = 1; dut.eval();
#if VM_TRACE
        if (wave) wave->dump(context.time());
#endif
        context.timeInc(timing.cycle_fs - timing.cycle_fs / 2);
        memory.advance();
        return sample;
    }
    void write(unsigned address, std::uint32_t data) {
        dut.s_axi_control_awaddr = address; dut.s_axi_control_awvalid = 1;
        dut.s_axi_control_wdata = data; dut.s_axi_control_wstrb = 15;
        dut.s_axi_control_wvalid = 1; dut.s_axi_control_bready = 1;
        bool done = false;
        while (!done) {
            auto got = step();
            if (got.aw) dut.s_axi_control_awvalid = 0;
            if (got.w) dut.s_axi_control_wvalid = 0;
            if (got.b) {
                if (got.bresp) throw std::runtime_error("AXI-Lite write response error");
                done = true;
            }
        }
        dut.s_axi_control_bready = 0;
    }
    std::uint32_t read(unsigned address) {
        dut.s_axi_control_araddr = address; dut.s_axi_control_arvalid = 1;
        dut.s_axi_control_rready = 1;
        for (;;) {
            auto got = step();
            if (got.ar) dut.s_axi_control_arvalid = 0;
            if (got.r) {
                dut.s_axi_control_rready = 0;
                if (got.rresp) throw std::runtime_error("AXI-Lite read response error");
                return got.data;
            }
        }
    }
    std::uint64_t read64(unsigned address) {
        const auto lo = read(address); const auto hi = read(address + 4);
        return lo | (std::uint64_t(hi) << 32);
    }
    void run(const YAML::Node& config, Workload& workload) {
        const auto expected_dram=config["expected_dram_period_fs"].as<std::uint64_t>();
        if(expected_dram && (expected_dram>timing.dram_fs ? expected_dram-timing.dram_fs : timing.dram_fs-expected_dram)>=1000)
            throw std::runtime_error("Calibration DRAM clock mismatch");
        const auto p = config["parameters"];
        const auto benchmark = config["kernel"].as<std::string>() == "memory_benchmark";
        const auto previous = read(abi::GENERATION);
        write(abi::BASE0, Workload::base); write(abi::BASE0 + 4, Workload::base >> 32);
        if (benchmark) {
            if (read(abi::SIGNATURE) != 0x4d424e31u) throw std::runtime_error("Benchmark signature mismatch");
            write(abi::WORDS, p["words"].as<unsigned>());
            write(abi::OPERATIONS, p["operations"].as<unsigned>());
            write(abi::STRIDE, p["stride"].as<unsigned>());
            write(abi::SEED, p["seed"].as<unsigned>());
            write(abi::MODE, p["mode"].as<unsigned>());
        } else write(abi::N, p["n"].as<unsigned>());
        const auto start_ticks = timing.ticks;
        write(abi::COMMAND, 1);
        for (;;) {
            auto status = read(abi::COMMAND);
            if (status & abi::ERROR) throw std::runtime_error("Accelerator AXI error status");
            if (!(status & abi::BUSY) && (status & abi::CORE_DONE) && (status & abi::DRAINED)) break;
        }
        if (read(abi::GENERATION) != previous + 1) throw std::runtime_error("Generation counter mismatch");
        const auto core = read64(abi::CORE_CYCLES), drain = read64(abi::DRAIN_CYCLES);
        const auto checksum = benchmark ? read(abi::CHECKSUM) : 0;
        if (checksum != workload.checksum || workload.bytes != workload.expected)
            throw std::runtime_error("Functional oracle/checksum/guard mismatch");
        if (!core || drain < core || !memory.empty() || timing.ticks == start_ticks)
            throw std::runtime_error("Missing core/drain/Ramulator completion evidence");
        std::ofstream out("result.json");
        if (!out) throw std::runtime_error("Cannot create result.json");
        out << "{\"status\":\"PASS\",\"functional_status\":\"pass\",\"core_cycles\":" << core
            << ",\"drain_cycles\":" << drain << ",\"axi_reads\":" << memory.axi_reads
            << ",\"axi_writes\":" << memory.axi_writes << ",\"dram_reads\":" << memory.dram_reads
            << ",\"dram_writes\":" << memory.dram_writes << ",\"dram_ticks\":" << timing.ticks - start_ticks
            << ",\"checksum\":" << checksum << ",\"kernel_period_fs\":" << timing.cycle_fs
            << ",\"dram_period_fs\":" << timing.dram_fs << "}\n";
        out.flush(); if (!out) throw std::runtime_error("Cannot finish result.json");
    }
};

int main(int argc, char** argv) {
    try {
        if (argc != 2) throw std::runtime_error("Usage: kernel-sim CASE.json");
        const auto config = YAML::LoadFile(argv[1]);
        const auto p = config["parameters"];
        const auto benchmark = config["kernel"].as<std::string>() == "memory_benchmark";
        auto value = [&](const char* key, unsigned fallback) { return p[key] ? p[key].as<unsigned>() : fallback; };
        Workload workload(benchmark, value("words", 128), value("operations", 128),
                          value("stride", 7), value("seed", 12345), value("mode", 0), value("n", 513));
        Simulation simulation(workload, config["period_ns"].as<long double>(),
                              Transport{config["delay_fs"]["read_forward"].as<std::uint64_t>(),
                                        config["delay_fs"]["read_return"].as<std::uint64_t>(),
                                        config["delay_fs"]["write_forward"].as<std::uint64_t>(),
                                        config["delay_fs"]["write_return"].as<std::uint64_t>()},
                              config["max_cycles"].as<std::uint64_t>(), config["trace"].as<bool>());
        simulation.run(config, workload);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "ERROR: " << error.what() << '\n';
        return 1;
    }
}
