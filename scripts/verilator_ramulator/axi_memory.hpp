#pragma once
#include <algorithm>
#include <cstdint>
#include <deque>
#include <memory>
#include <optional>
#include <stdexcept>
#include <vector>

// A bounded, backpressured 32-bit AXI4 slave. AW and W are independent.
// IDs and responses remain stable until handshake; responses are ordered.
// Writes acknowledge Ramulator enqueue (as MDPI does), not physical persistence.
template<class Clock> class AxiMemory {
    struct Address {
        std::uint64_t address;
        unsigned id, len, size, burst, beat = 0;
        std::uint64_t at(unsigned index) const {
            const std::uint64_t size_bytes = 1u << size;
            if (burst == 0) return address;
            auto next = (address / size_bytes + index) * size_bytes;
            if (!index) next = address;
            if (burst == 2) {
                const auto span = (len + 1) * size_bytes;
                next = address / span * span + (next % span);
            }
            return next;
        }
        unsigned bytes(unsigned index) const {
            return (1u << size) - (at(index) % (1u << size));
        }
    };
    struct Read {
        Address addr;
        std::vector<std::uint32_t> data;
        bool submitted = false, completed = false;
        std::uint64_t due = 0;
    };
    struct Data { std::uint32_t value; unsigned strobe; bool last; };
    Clock& timing;
    std::vector<std::uint8_t>& memory;
    std::uint64_t begin, latency, cycle = 0;
    std::shared_ptr<Read> read;
    std::deque<Address> aw;
    std::deque<Data> w;
    std::optional<std::pair<unsigned, std::uint64_t>> response;
    bool rv = false, bv = false;
    unsigned rid = 0, bid = 0;
    std::uint32_t data = 0;
    bool last = false;
    void validate(const Address& addr) const {
        if (addr.size > 2 || addr.len > 255 || addr.burst > 2 ||
            (addr.burst == 2 && ((addr.len != 1 && addr.len != 3 && addr.len != 7 && addr.len != 15) ||
                                (addr.address % (1u << addr.size)))))
            throw std::runtime_error("Unsupported AXI4 transfer encoding");
        for (unsigned i = 0; i <= addr.len; ++i) {
            auto at = addr.at(i);
            if (at < begin || at - begin >= memory.size() ||
                addr.bytes(i) > memory.size() - (at - begin) ||
                at / 4096 != addr.address / 4096)
                throw std::runtime_error("Out-of-range or 4-KiB crossing AXI4 burst");
        }
    }
    std::uint32_t load(std::uint64_t address) const {
        const auto aligned = address & ~std::uint64_t(3);
        if (aligned < begin || aligned - begin + 4 > memory.size())
            throw std::runtime_error("Unmapped read lane");
        std::uint32_t value = 0;
        for (unsigned i = 0; i < 4; ++i) value |= std::uint32_t(memory[aligned - begin + i]) << (8 * i);
        return value;
    }
public:
    std::uint64_t axi_reads = 0, axi_writes = 0, dram_reads = 0, dram_writes = 0;
    AxiMemory(Clock& clock, std::vector<std::uint8_t>& bytes, std::uint64_t start, std::uint64_t delay)
        : timing(clock), memory(bytes), begin(start), latency(delay) {}
    template<class Dut> void drive(Dut& dut) const {
        dut.m_axi_0_arready = !read && !rv;
        dut.m_axi_0_awready = aw.size() < 16;
        dut.m_axi_0_wready = w.size() < 256;
        dut.m_axi_0_rvalid = rv; dut.m_axi_0_rid = rid;
        dut.m_axi_0_rdata = data; dut.m_axi_0_rresp = 0; dut.m_axi_0_rlast = last;
        dut.m_axi_0_bvalid = bv; dut.m_axi_0_bid = bid; dut.m_axi_0_bresp = 0;
    }
    template<class Dut> void sample(const Dut& dut) {
        if (rv && dut.m_axi_0_rready) {
            rv = false;
            if (last) read.reset();
            else { ++read->addr.beat; read->submitted = false; read->completed = false; }
        }
        if (bv && dut.m_axi_0_bready) { bv = false; response.reset(); }
        if (dut.m_axi_0_arvalid && dut.m_axi_0_arready) {
            Address addr{dut.m_axi_0_araddr, dut.m_axi_0_arid, dut.m_axi_0_arlen,
                         dut.m_axi_0_arsize, dut.m_axi_0_arburst};
            validate(addr);
            read = std::make_shared<Read>(); read->addr = addr;
            for (unsigned i = 0; i <= addr.len; ++i) read->data.push_back(load(addr.at(i)));
            ++axi_reads;
        }
        if (dut.m_axi_0_awvalid && dut.m_axi_0_awready) {
            Address addr{dut.m_axi_0_awaddr, dut.m_axi_0_awid, dut.m_axi_0_awlen,
                         dut.m_axi_0_awsize, dut.m_axi_0_awburst};
            validate(addr); aw.push_back(addr); ++axi_writes;
        }
        if (dut.m_axi_0_wvalid && dut.m_axi_0_wready)
            w.push_back({dut.m_axi_0_wdata, dut.m_axi_0_wstrb, bool(dut.m_axi_0_wlast)});
    }
    void advance() {
        if (read && !read->submitted) {
            const auto request = read;
            if (timing.read(request->addr.at(request->addr.beat), request->addr.bytes(request->addr.beat),
                            [this, request](auto&) {
                                request->completed = true; request->due = cycle + latency + 1;
                            })) {
                read->submitted = true; ++dram_reads;
            }
        }
        if (!response && !aw.empty() && !w.empty()) {
            auto& addr = aw.front(); const auto beat = w.front();
            if (beat.last != (addr.beat == addr.len)) throw std::runtime_error("AXI WLAST mismatch");
            const auto address = addr.at(addr.beat);
            const unsigned lane = address % 4, count = addr.bytes(addr.beat);
            const unsigned mask = ((1u << count) - 1) << lane;
            if (beat.strobe & ~mask) throw std::runtime_error("WSTRB outside AXI transfer lanes");
            if (!beat.strobe || timing.write(address, count)) {
                if (beat.strobe) ++dram_writes;
                for (unsigned i = 0; i < 4; ++i)
                    if (beat.strobe & (1u << i))
                        memory[(address & ~std::uint64_t(3)) - begin + i] = beat.value >> (8 * i);
                w.pop_front();
                if (beat.last) { response = std::make_pair(addr.id, cycle + latency + 1); aw.pop_front(); }
                else ++addr.beat;
            }
        }
        timing.advance(); ++cycle;
        if (read && read->completed && !rv && cycle >= read->due) {
            rv = true; rid = read->addr.id; data = read->data[read->addr.beat];
            last = read->addr.beat == read->addr.len;
        }
        if (response && cycle >= response->second) { bv = true; bid = response->first; }
    }
    bool empty() const { return !read && aw.empty() && w.empty() && !response && !rv && !bv; }
};
