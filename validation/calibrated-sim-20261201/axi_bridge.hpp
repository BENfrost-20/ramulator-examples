#pragma once

#include <algorithm>
#include <cstdint>
#include <deque>
#include <ostream>
#include <stdexcept>
#include <vector>

#include "ramulator_timing.hpp"

// Common time unit: ninths of a picosecond. All clock periods are integral.
using Time = std::uint64_t;
constexpr Time a_period = 90000;

struct BridgeConfig {
    Time c_period;
    Time read_forward, read_return, write_forward, write_return;
    unsigned read_pipeline, posted_b, a_write_gap, c_write_gap, c_data_bytes;
    bool trace;
};

class AxiBridge {
public:
    AxiBridge(Vfpga_kernel& dut, RamulatorTiming& dram, const BridgeConfig& config,
              std::vector<std::uint32_t>& slab, std::uint64_t base,
              std::uint64_t bank_base, std::ostream& out, const std::string& id)
        : dut_(dut), dram_(dram), cfg_(config), slab_(slab), base_(base),
          bank_base_(bank_base), out_(out), id_(id) {}

    void drive(Time now) {
        while (next_c_ <= now) {
            dram_.advance_cycle();
            controller_edge();
            next_c_ += cfg_.c_period;
        }
        dut_.m_axi_0_arready = reads_.size() < queue_depth;
        dut_.m_axi_0_awready = writes_.size() + addresses_.size() < queue_depth;
        dut_.m_axi_0_wready = data_.size() + writes_.size() < queue_depth
            && (!cfg_.a_write_gap || (!addresses_.empty()
                && now >= addresses_.front().at + cfg_.a_write_gap * a_period));
        dut_.m_axi_0_rvalid = response_ready(reads_, now, cfg_.read_return);
        dut_.m_axi_0_bvalid = response_ready(writes_, now, cfg_.write_return);
        if (dut_.m_axi_0_rvalid) {
            dut_.m_axi_0_rid = reads_.front().address.id;
            dut_.m_axi_0_rdata = reads_.front().value;
        }
        if (dut_.m_axi_0_bvalid) dut_.m_axi_0_bid = writes_.front().address.id;
    }

    void sample(Time now) {
        if (dut_.m_axi_0_rvalid) response(reads_, now, dut_.m_axi_0_rready, false);
        if (dut_.m_axi_0_bvalid) response(writes_, now, dut_.m_axi_0_bready, true);
        if (dut_.m_axi_0_arvalid && dut_.m_axi_0_arready) {
            const auto ar = address(dut_.m_axi_0_araddr, dut_.m_axi_0_arid,
                                   dut_.m_axi_0_arsize, dut_.m_axi_0_arlen, now);
            reads_.push_back({ar, now, now + cfg_.read_forward, 0, 0, ++read_count});
        }
        if (dut_.m_axi_0_awvalid && dut_.m_axi_0_awready) {
            addresses_.push_back(address(dut_.m_axi_0_awaddr, dut_.m_axi_0_awid,
                                         dut_.m_axi_0_awsize, dut_.m_axi_0_awlen, now));
        }
        if (dut_.m_axi_0_wvalid && dut_.m_axi_0_wready) {
            if (!dut_.m_axi_0_wlast) throw std::runtime_error("Missing WLAST");
            data_.push_back({now, dut_.m_axi_0_wdata, dut_.m_axi_0_wstrb});
        }
        if (!addresses_.empty() && !data_.empty()) {
            const auto aw = addresses_.front();
            const auto w = data_.front();
            const auto start = std::max(aw.at, w.at) + cfg_.write_forward;
            writes_.push_back({aw, w.at, start, w.value, w.strobe, ++write_count});
            addresses_.pop_front();
            data_.pop_front();
        }
    }

    bool empty() const {
        return reads_.empty() && writes_.empty() && addresses_.empty() && data_.empty();
    }

    unsigned read_count = 0, write_count = 0;

private:
    struct Address {
        std::uint64_t offset;
        unsigned id, bytes;
        Time at, aw_c = 0;
    };
    struct WriteData {
        Time at;
        std::uint32_t value;
        unsigned strobe;
    };
    struct Transaction {
        Address address;
        Time data_a, due;
        std::uint32_t value;
        unsigned strobe, index;
        Time accepted_c = 0, response_c = 0, response_a = 0;
    };

    static constexpr unsigned queue_depth = 4;
    static constexpr unsigned guard = abi::GUARD / sizeof(std::uint32_t);
    Vfpga_kernel& dut_;
    RamulatorTiming& dram_;
    const BridgeConfig& cfg_;
    std::vector<std::uint32_t>& slab_;
    std::uint64_t base_, bank_base_;
    std::ostream& out_;
    std::string id_;
    Time next_c_ = cfg_.c_period;
    std::deque<Transaction> reads_, writes_;
    std::deque<Address> addresses_;
    std::deque<WriteData> data_;

    Address address(std::uint64_t value, unsigned id, unsigned size, unsigned len, Time now) {
        if (len || size > 2 || value < base_ || value - base_ >= (slab_.size() - 2 * guard) * 4
                || (value % (1U << size))) {
            throw std::runtime_error("Unsupported AXI address or burst");
        }
        return {value - base_, id, 1U << size, now};
    }

    std::uint64_t dram_address(const Transaction& tx) const {
        return base_ - bank_base_ + tx.address.offset;
    }

    void controller_edge() {
        for (auto& tx : reads_) {
            if (tx.accepted_c || tx.due > next_c_) continue;
            const auto accepted = dram_.read(dram_address(tx), tx.address.bytes,
                [this, &tx](Ramulator::Request&) {
                    tx.response_c = next_c_ + cfg_.read_pipeline * cfg_.c_period;
                });
            if (!accepted) break;
            tx.accepted_c = next_c_;
            tx.value = slab_.at(guard + tx.address.offset / 4);
            break;
        }
        issue_write_address();
        for (auto& tx : writes_) {
            if (tx.accepted_c) continue;
            if (!tx.address.aw_c ||
                std::max(tx.due, tx.address.aw_c + cfg_.c_write_gap * cfg_.c_period) > next_c_) break;
            if (!dram_.write(dram_address(tx), tx.address.bytes)) break;
            tx.accepted_c = next_c_;
            tx.response_c = next_c_ + cfg_.posted_b * cfg_.c_period;
            auto& word = slab_.at(guard + tx.address.offset / 4);
            for (unsigned lane = 0; lane < 4; ++lane) {
                if (tx.strobe & (1U << lane)) {
                    const auto mask = std::uint32_t{0xff} << (8 * lane);
                    word = (word & ~mask) | (tx.value & mask);
                }
            }
            break;
        }
    }

    void issue_write_address() {
        // AW may reach C while W is still stalled at A. Model this independently
        // using the observed min AW/W gap at both taps.
        const auto w_delay = cfg_.a_write_gap * a_period + cfg_.write_forward;
        const auto c_gap = cfg_.c_write_gap * cfg_.c_period;
        const auto aw_delay = w_delay > c_gap ? w_delay - c_gap : 0;
        auto issue = [&](Address& aw) {
            if (aw.at + aw_delay <= next_c_) aw.aw_c = next_c_;
        };
        for (auto& tx : writes_) {
            if (!tx.address.aw_c) {
                issue(tx.address);
                return;
            }
        }
        for (auto& aw : addresses_) {
            if (!aw.aw_c) {
                issue(aw);
                return;
            }
        }
    }

    bool response_ready(const std::deque<Transaction>& queue, Time now, Time delay) const {
        return !queue.empty() && queue.front().response_c && now >= queue.front().response_c + delay;
    }

    void response(std::deque<Transaction>& queue, Time now, bool ready, bool write) {
        auto& tx = queue.front();
        if (!tx.response_a) tx.response_a = now;
        if (!ready) return;
        if (cfg_.trace) {
            const auto a_start = std::max(tx.address.at, tx.data_a);
            const auto a_ns = double(tx.response_a - a_start) / 9000;
            const auto c_ns = double(tx.response_c - tx.accepted_c) / 9000;
            const auto lane = dram_address(tx) % cfg_.c_data_bytes / 4;
            out_ << id_ << '\t' << (write ? "write" : "read") << '\t' << tx.index
                 << "\t0x" << std::hex << (base_ + tx.address.offset) << "\t0x" << dram_address(tx)
                 << '\t' << tx.strobe << '\t' << (std::uint64_t(tx.strobe) << (lane * 4))
                 << std::dec << '\t' << tx.address.at / a_period << '\t' << tx.data_a / a_period
                 << '\t' << tx.response_a / a_period
                 << '\t' << (write ? tx.address.aw_c : tx.accepted_c) / cfg_.c_period
                 << '\t' << tx.accepted_c / cfg_.c_period << '\t' << tx.response_c / cfg_.c_period
                 << '\t' << (tx.response_a - a_start) / a_period
                 << '\t' << (tx.response_c - tx.accepted_c) / cfg_.c_period
                 << '\t' << a_ns << '\t' << c_ns << '\t' << a_ns - c_ns
                 << '\t' << double(tx.accepted_c - a_start) / 9000
                 << '\t' << double(tx.response_a - tx.response_c) / 9000 << '\n';
        }
        queue.pop_front();
    }
};
