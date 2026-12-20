// Offline protocol/oracle tests; no replacement for the real Ramulator smoke.
#include "axi_memory.hpp"
#include "workload.hpp"
#include "memory_benchmark.c"
#include <cassert>
#include <cstring>
#include <functional>
#include <iostream>

struct FakeClock {
    unsigned ticks = 0;
    std::uint64_t now_fs=0, dram_fs=1;
    std::vector<std::uint64_t> read_times,write_times;
    bool accept = true;
    std::deque<std::pair<unsigned, std::function<void()>>> callbacks;
    std::vector<std::uint64_t> read_addresses;
    template<class Callback> bool read(std::uint64_t address, int, Callback done) {
        if (!accept) return false;
        read_addresses.push_back(address); read_times.push_back(now_fs);
        callbacks.push_back({ticks + 2, [done] { int request = 0; done(request); }});
        return true;
    }
    bool write(std::uint64_t, int) { if(accept) write_times.push_back(now_fs); return accept; }
    template<class Service> void advance(Service service) {
        ++ticks; now_fs=ticks;
        while (!callbacks.empty() && callbacks.front().first <= ticks) {
            auto done = callbacks.front().second; callbacks.pop_front(); done();
        }
        service();
    }
};
struct Bus {
    std::uint64_t m_axi_0_araddr = 4096, m_axi_0_awaddr = 4096;
    unsigned m_axi_0_arready=0, m_axi_0_arvalid=0, m_axi_0_arid=5, m_axi_0_arlen=0,
             m_axi_0_arsize=2, m_axi_0_arburst=1, m_axi_0_rready=0,
             m_axi_0_rvalid=0, m_axi_0_rid=0, m_axi_0_rdata=0, m_axi_0_rresp=0, m_axi_0_rlast=0,
             m_axi_0_awready=0, m_axi_0_awvalid=0, m_axi_0_awid=3, m_axi_0_awlen=0,
             m_axi_0_awsize=2, m_axi_0_awburst=1, m_axi_0_wready=0, m_axi_0_wvalid=0,
             m_axi_0_wdata=0, m_axi_0_wstrb=15, m_axi_0_wlast=1,
             m_axi_0_bvalid=0, m_axi_0_bready=0, m_axi_0_bid=0, m_axi_0_bresp=0;
};
unsigned response_delay(unsigned delay) {
    FakeClock clock;
    std::vector<std::uint8_t> bytes(64, 0x12);
    AxiMemory<FakeClock> memory(clock, bytes, 4096, Transport{0,delay,0,delay});
    Bus bus;
    memory.drive(bus); bus.m_axi_0_arvalid=1; memory.sample(bus); bus.m_axi_0_arvalid=0;
    unsigned cycles=0;
    do { memory.advance(); memory.drive(bus); ++cycles; } while (!bus.m_axi_0_rvalid && cycles<100);
    assert(bus.m_axi_0_rvalid && bus.m_axi_0_rid==5 && bus.m_axi_0_rlast);
    return cycles;
}
void read_burst(unsigned burst, unsigned len, const std::vector<std::uint64_t>& expected) {
    FakeClock clock;
    std::vector<std::uint8_t> bytes(64, 0x12);
    AxiMemory<FakeClock> memory(clock, bytes, 4096, Transport{});
    Bus bus;
    bus.m_axi_0_arburst=burst; bus.m_axi_0_arlen=len;
    bus.m_axi_0_araddr=4104;
    memory.drive(bus); bus.m_axi_0_arvalid=1; memory.sample(bus); bus.m_axi_0_arvalid=0;
    for (unsigned beat=0; beat<=len; ++beat) {
        for (unsigned i=0; i<10; ++i) { memory.advance(); memory.drive(bus); if(bus.m_axi_0_rvalid) break; }
        assert(bus.m_axi_0_rvalid && bus.m_axi_0_rid==5);
        assert(bus.m_axi_0_rlast==(beat==len));
        assert(bus.m_axi_0_rdata==0x12121212u);
        for (unsigned i=0;i<3;++i) {
            memory.sample(bus); memory.advance(); memory.drive(bus);
            assert(bus.m_axi_0_rvalid && bus.m_axi_0_rdata==0x12121212u);
        }
        bus.m_axi_0_rready=1; memory.sample(bus); bus.m_axi_0_rready=0;
    }
    assert(clock.read_addresses==expected);
    assert(memory.axi_reads==1 && memory.dram_reads==len+1 && memory.empty());
}
void directional_delays() {
    assert(Transport::rounded(4,3)==6);
    for(bool write: {false,true}) {
        for(unsigned forward: {0u,5u}) for(unsigned back: {0u,7u}) {
            FakeClock clock;
            std::vector<std::uint8_t> bytes(64,0xa5);
            AxiMemory<FakeClock> memory(clock,bytes,4096,write?Transport{0,0,forward,back}:Transport{forward,back,0,0});
            Bus bus; memory.drive(bus);
            if(write) { bus.m_axi_0_awvalid=1; bus.m_axi_0_wvalid=1; }
            else bus.m_axi_0_arvalid=1;
            memory.sample(bus); bus.m_axi_0_awvalid=0; bus.m_axi_0_wvalid=0; bus.m_axi_0_arvalid=0;
            unsigned visible=0;
            for(unsigned tick=1;tick<30;++tick) {
                memory.advance(); memory.drive(bus);
                if(write?bus.m_axi_0_bvalid:bus.m_axi_0_rvalid) { visible=tick; break; }
            }
            const auto submitted=write?clock.write_times[0]:clock.read_times[0];
            assert(submitted==std::max(1u,forward));
            assert(visible==submitted+(write?0:2)+back);
        }
    }
    // AW and W have independent timestamps: later W delays commit independently.
    FakeClock clock; std::vector<std::uint8_t> bytes(64,0xa5);
    AxiMemory<FakeClock> memory(clock,bytes,4096,Transport{0,0,5,0});
    Bus bus; memory.drive(bus); bus.m_axi_0_awvalid=1; memory.sample(bus); bus.m_axi_0_awvalid=0;
    for(int i=0;i<3;++i) memory.advance();
    memory.drive(bus); bus.m_axi_0_wvalid=1; memory.sample(bus); bus.m_axi_0_wvalid=0;
    for(int i=0;i<6;++i) memory.advance();
    assert(clock.write_times[0]==8);
}
int main() {
    directional_delays();
    assert(response_delay(4)==response_delay(0)+4);
    read_burst(0, 3, {4104,4104,4104,4104});
    read_burst(1, 3, {4104,4108,4112,4116});
    read_burst(2, 3, {4104,4108,4096,4100});
    FakeClock clock;
    std::vector<std::uint8_t> bytes(64,0xa5);
    AxiMemory<FakeClock> memory(clock,bytes,4096,Transport{0,3,0,3});
    Bus bus;
    // W precedes AW; requests remain buffered under Ramulator backpressure.
    clock.accept=false;
    memory.drive(bus); bus.m_axi_0_wvalid=1; bus.m_axi_0_wlast=0;
    bus.m_axi_0_wdata=0x12345678; memory.sample(bus); bus.m_axi_0_wvalid=0;
    memory.advance(); memory.drive(bus);
    bus.m_axi_0_awvalid=1; bus.m_axi_0_awlen=1;
    memory.sample(bus); bus.m_axi_0_awvalid=0;
    memory.advance(); assert(memory.dram_writes==0 && bytes[0]==0xa5);
    clock.accept=true; memory.advance(); memory.drive(bus);
    bus.m_axi_0_wvalid=1; bus.m_axi_0_wlast=1; bus.m_axi_0_wdata=0xabcdef01;
    bus.m_axi_0_wstrb=5; memory.sample(bus); bus.m_axi_0_wvalid=0;
    for (unsigned i=0;i<5;++i) memory.advance();
    memory.drive(bus); assert(bus.m_axi_0_bvalid && bus.m_axi_0_bid==3);
    assert(bytes[0]==0x78 && bytes[3]==0x12 && bytes[4]==0x01 && bytes[5]==0xa5 && bytes[6]==0xcd);
    memory.sample(bus); memory.advance(); memory.drive(bus); assert(bus.m_axi_0_bvalid);
    bus.m_axi_0_bready=1; memory.sample(bus);
    assert(memory.empty() && memory.axi_writes==1 && memory.dram_writes==3);
    // Invalid requests fail rather than wrapping into an ideal memory slab.
    bus.m_axi_0_araddr=0; bus.m_axi_0_arvalid=1; memory.drive(bus);
    bool rejected=false;
    try { memory.sample(bus); } catch(const std::runtime_error&) { rejected=true; }
    assert(rejected);
    for (unsigned mode=0;mode<7;++mode) {
        Workload workload(true,128,128,7,12345,mode,513);
        std::vector<std::uint32_t> actual(workload.bytes.size()/4);
        std::memcpy(actual.data(),workload.bytes.data(),workload.bytes.size());
        auto sum=memory_benchmark(actual.data()+64,128,128,7,12345,mode);
        assert(sum==workload.checksum);
        assert(!std::memcmp(actual.data(),workload.expected.data(),workload.expected.size()));
        if(mode==0) assert(sum==3637153849u);
    }
    Workload probe(false,128,128,7,12345,0,513);
    assert(probe.expected.size()==(513+128)*4 && probe.expected[0]==0xa5);
    std::cout << "PASS oracle, guards, bursts, IDs, response stability, WSTRB, latency and backpressure\n";
}
