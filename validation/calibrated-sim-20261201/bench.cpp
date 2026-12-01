#include "Vfpga_kernel.h"
#include "verilated.h"

#include <algorithm>
#include <fstream>
#include <iomanip>
#include <iostream>

#include "abi.hpp"
#include "axi_bridge.hpp"
#include "oracle.h"

struct Case {
    std::string id;
    unsigned mode, words, operations, stride, seed, reads, writes;
    std::uint64_t base;
    bool trace;
};

class Bench {
public:
    Bench(const Case& test, const char* yaml, BridgeConfig cfg, std::uint64_t bank_base,
          std::ostream& trace)
        : dram_(yaml, cfg.c_period / 9000.L), slab_(test.words + 2 * guard, canary),
          bus_(dut_, dram_, cfg, slab_, test.base, bank_base, trace, test.id), test_(test) {}

    void run(std::ostream& result) {
        std::vector<std::uint32_t> input(test_.words + 2 * GUARD_WORDS);
        init_buffer(input.data(), test_.words, test_.seed, test_.mode);
        std::copy_n(input.data() + GUARD_WORDS, test_.words, slab_.data() + guard);
        auto expected = slab_;
        auto wanted = oracle(expected.data() + guard, test_.words, test_.operations,
                             test_.stride, test_.seed, test_.mode);
        dut_.ap_rst_n = 0;
        dut_.m_axi_0_rresp = dut_.m_axi_0_bresp = 0;
        dut_.m_axi_0_rlast = 1;
        for (unsigned i = 0; i < 8; ++i) step();
        dut_.ap_rst_n = 1;
        if (read(abi::SIGNATURE) != abi::BENCHMARK_ID) throw std::runtime_error("Benchmark ABI");
        write(abi::BASE0, std::uint32_t(test_.base));
        write(abi::BASE0 + 4, std::uint32_t(test_.base >> 32));
        write(abi::WORDS, test_.words);
        write(abi::OPERATIONS, test_.operations);
        write(abi::STRIDE, test_.stride);
        write(abi::SEED, test_.seed);
        write(abi::MODE, test_.mode);
        write(abi::COMMAND, 1);
        unsigned status;
        do status = read(abi::COMMAND); while (!(status & abi::DRAINED));
        const auto core = read64(abi::CORE_CYCLES);
        const auto drain = read64(abi::DRAIN_CYCLES);
        const auto checksum = read(abi::CHECKSUM);
        if (status & (abi::ERROR | abi::BUSY) || read(abi::GENERATION) != 1
                || !core || drain < core || !bus_.empty() || checksum != wanted || slab_ != expected
                || bus_.read_count != test_.reads || bus_.write_count != test_.writes) {
            throw std::runtime_error("Oracle, guards, status or AXI counts differ for " + test_.id);
        }
        result << test_.id << '\t' << core << '\t' << drain << '\t' << checksum
               << '\t' << bus_.read_count << '\t' << bus_.write_count << "\tpass\n";
    }

private:
    static constexpr auto guard = abi::GUARD / sizeof(std::uint32_t);
    static constexpr std::uint32_t canary = 0xa5a5a5a5;
    Time now_ = 0;
    Vfpga_kernel dut_;
    RamulatorTiming dram_;
    std::vector<std::uint32_t> slab_;
    AxiBridge bus_;
    Case test_;

    void step() {
        if (now_ / a_period > 20000000) throw std::runtime_error("Simulation watchdog");
        dut_.ap_clk = 0;
        bus_.drive(now_);
        dut_.eval();
        if (dut_.ap_rst_n) bus_.sample(now_);
        dut_.ap_clk = 1;
        dut_.eval();
        now_ += a_period;
    }

    void evaluate() {
        dut_.ap_clk = 0;
        dut_.eval();
    }

    void write(unsigned reg, unsigned value) {
        dut_.s_axi_control_awaddr = reg;
        dut_.s_axi_control_wdata = value;
        dut_.s_axi_control_wstrb = 15;
        dut_.s_axi_control_awvalid = dut_.s_axi_control_wvalid = 1;
        dut_.s_axi_control_bready = 0;
        while (dut_.s_axi_control_awvalid || dut_.s_axi_control_wvalid) {
            evaluate();
            bool aw = dut_.s_axi_control_awready, w = dut_.s_axi_control_wready;
            step();
            if (aw) dut_.s_axi_control_awvalid = 0;
            if (w) dut_.s_axi_control_wvalid = 0;
        }
        while (!dut_.s_axi_control_bvalid) step();
        if (dut_.s_axi_control_bresp) throw std::runtime_error("AXI-Lite BRESP");
        dut_.s_axi_control_bready = 1;
        step();
        dut_.s_axi_control_bready = 0;
    }

    unsigned read(unsigned reg) {
        dut_.s_axi_control_araddr = reg;
        dut_.s_axi_control_arvalid = 1;
        dut_.s_axi_control_rready = 0;
        evaluate();
        while (!dut_.s_axi_control_arready) step();
        step();
        dut_.s_axi_control_arvalid = 0;
        while (!dut_.s_axi_control_rvalid) step();
        if (dut_.s_axi_control_rresp) throw std::runtime_error("AXI-Lite RRESP");
        const auto value = dut_.s_axi_control_rdata;
        dut_.s_axi_control_rready = 1;
        step();
        dut_.s_axi_control_rready = 0;
        return value;
    }

    std::uint64_t read64(unsigned reg) {
        const auto low = read(reg);
        return (std::uint64_t(read(reg + 4)) << 32) | low;
    }
};

int main(int argc, char** argv) try {
    if (argc != 7) throw std::runtime_error("Usage: bench YAML BRIDGE CASES RESULTS TRACE BANK_BASE");
    Verilated::commandArgs(argc, argv);
    std::ifstream config(argv[2]), cases(argv[3]);
    std::ofstream result(argv[4]), trace(argv[5]);
    BridgeConfig cfg{};
    if (!(config >> cfg.c_period >> cfg.read_forward >> cfg.read_return >> cfg.write_forward
          >> cfg.write_return >> cfg.read_pipeline >> cfg.posted_b >> cfg.a_write_gap
          >> cfg.c_write_gap >> cfg.c_data_bytes) || !cases || !result || !trace || !cfg.c_period) {
        throw std::runtime_error("Invalid input or output");
    }
    const auto bank_base = std::stoull(argv[6]);
    result << "id\tcore_cycles\tdrain_cycles\tchecksum\treads\twrites\tstatus\n";
    trace << "id\tkind\tindex\ta_addr\tc_addr\ta_wstrb\tc_wstrb\ta_req\ta_w\ta_resp"
          << "\tc_req\tc_w\tc_resp\tL_A_cycles\tL_C_cycles\tL_A_ns\tL_C_ns\tA_minus_C_ns"
          << "\tforward_assumed_ns\treturn_assumed_ns\n" << std::setprecision(10);
    Case test{};
    while (cases >> test.id >> test.mode >> test.words >> test.operations >> test.stride
                 >> test.seed >> test.reads >> test.writes >> test.base >> test.trace) {
        cfg.trace = test.trace;
        Bench(test, argv[1], cfg, bank_base, trace).run(result);
    }
    if (!cases.eof() || !result || !trace) throw std::runtime_error("Malformed case or failed output");
    return 0;
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
