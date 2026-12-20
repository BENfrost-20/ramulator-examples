#pragma once
#include <algorithm>
#include <cstdint>
#include <deque>
#include <memory>
#include <optional>
#include <stdexcept>
#include <vector>
#include "transport.hpp"

// A bounded, backpressured 32-bit AXI4 slave. AW and W are independent.
// IDs and responses remain stable until handshake; responses are ordered.
// Writes acknowledge Ramulator enqueue (as MDPI does), not physical persistence.
template<class Clock> class AxiMemory {
    struct Address {
        std::uint64_t address;
        unsigned id, len, size, burst, beat = 0;
        std::uint64_t due = 0;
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
        unsigned issued = 0;
        std::vector<bool> completed;
        std::vector<std::uint64_t> due;
    };
    struct Data { std::uint32_t value; unsigned strobe; bool last; std::uint64_t due; unsigned offset = 0; };
    Clock& timing;
    std::vector<std::uint8_t>& memory;
    std::uint64_t begin;
    Transport transport;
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
    AxiMemory(Clock& clock, std::vector<std::uint8_t>& bytes, std::uint64_t start, Transport delay)
        : timing(clock), memory(bytes), begin(start), transport(delay.quantized(clock.dram_fs)) {}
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
            else ++read->addr.beat;
        }
        if (bv && dut.m_axi_0_bready) { bv = false; response.reset(); }
        if (dut.m_axi_0_arvalid && dut.m_axi_0_arready) {
            Address addr{dut.m_axi_0_araddr, dut.m_axi_0_arid, dut.m_axi_0_arlen,
                         dut.m_axi_0_arsize, dut.m_axi_0_arburst};
            validate(addr);
            addr.due = timing.now_fs + transport.read_forward;
            read = std::make_shared<Read>(); read->addr = addr;
            read->data.resize(addr.len+1); read->due.resize(addr.len+1);
            read->completed.resize(addr.len+1,false);
            ++axi_reads;
        }
        if (dut.m_axi_0_awvalid && dut.m_axi_0_awready) {
            Address addr{dut.m_axi_0_awaddr, dut.m_axi_0_awid, dut.m_axi_0_awlen,
                         dut.m_axi_0_awsize, dut.m_axi_0_awburst};
            validate(addr); addr.due=timing.now_fs+transport.write_forward;
            aw.push_back(addr); ++axi_writes;
        }
        if (dut.m_axi_0_wvalid && dut.m_axi_0_wready)
            w.push_back({dut.m_axi_0_wdata, dut.m_axi_0_wstrb, bool(dut.m_axi_0_wlast),
                         timing.now_fs+transport.write_forward});
    }
    void service() {
        if (read && read->issued <= read->addr.len && timing.now_fs >= read->addr.due) {
            const auto request=read;
            const auto beat=request->issued;
            if(timing.read(request->addr.at(beat),request->addr.bytes(beat),
                           [this,request,beat](auto&) {
                               request->completed[beat]=true;
                               request->due[beat]=timing.now_fs+transport.read_return;
                           })) {
                request->data[beat]=load(request->addr.at(beat));
                ++request->issued; ++dram_reads;
            }
        }
        if (!response && !aw.empty() && !w.empty() && timing.now_fs>=aw.front().due && timing.now_fs>=w.front().due) {
            auto& addr=aw.front(); auto& beat=w.front();
            if(beat.last!=(addr.beat==addr.len)) throw std::runtime_error("AXI WLAST mismatch");
            const auto address=addr.at(addr.beat);
            const unsigned lane=address%4, count=addr.bytes(addr.beat);
            const unsigned mask=((1u<<count)-1)<<lane;
            if(beat.strobe & ~mask) throw std::runtime_error("WSTRB outside AXI transfer lanes");
            auto offset=beat.offset;
            while(offset<4 && !(beat.strobe & (1u<<offset))) ++offset;
            unsigned length=0;
            while(offset+length<4 && (beat.strobe & (1u<<(offset+length)))) ++length;
            if(length && timing.write((address & ~std::uint64_t(3))+offset,length)) {
                ++dram_writes;
                for(unsigned i=offset;i<offset+length;++i)
                    memory[(address & ~std::uint64_t(3))-begin+i]=beat.value>>(8*i);
                offset+=length;
                while(offset<4 && !(beat.strobe & (1u<<offset))) ++offset;
            }
            beat.offset=offset;
            if(offset==4) {
                const bool final=beat.last; w.pop_front();
                if(final) { response=std::make_pair(addr.id,timing.now_fs+transport.write_return); aw.pop_front(); }
                else ++addr.beat;
            }
        }
    }
    void advance() {
        timing.advance([this] { service(); });
        if(read && !rv && read->completed[read->addr.beat] && timing.now_fs>=read->due[read->addr.beat]) {
            rv=true; rid=read->addr.id; data=read->data[read->addr.beat];
            last=read->addr.beat==read->addr.len;
        }
        if(response && timing.now_fs>=response->second) { bv=true; bid=response->first; }
    }
    bool empty() const { return !read && aw.empty() && w.empty() && !response && !rv && !bv; }
};
