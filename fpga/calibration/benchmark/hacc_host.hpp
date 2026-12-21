#pragma once
#include "oracle.h"
#include <cstdlib>

struct BenchmarkCase {
 uint32_t mode, words, operations, stride, seed;
};

// The first seven cases are the smoke run and front-load useful results.
static std::vector<BenchmarkCase> benchmark_cases(bool sweep) {
 std::vector<BenchmarkCase> cases;
 for(uint32_t mode=0;mode<MEM_MODE_COUNT;++mode)
  cases.push_back({mode,4096,257,1,12345});
 if(sweep)
  for(uint32_t words : {4096u,65536u,262144u})
   for(uint32_t stride : {0u,1u,31u,1024u})
    for(uint32_t mode=0;mode<MEM_MODE_COUNT;++mode)
     if(stride==0 || (mode!=MEM_REPEAT_READ && mode!=MEM_CHASE))
      cases.push_back({mode,words,16384,stride,12345});
 return cases;
}

static uint32_t trace_number(const char* text) {
 std::size_t used=0;
 const auto value=std::stoull(text,&used,10);
 if(used!=std::string(text).size() || value>UINT32_MAX)
  throw std::runtime_error("Invalid 32-bit trace argument");
 return uint32_t(value);
}

static BenchmarkCase trace_case(char** argv) {
 const std::string mode=argv[4];
 uint32_t index=0;
 while(index<MEM_MODE_COUNT && mode!=names[index]) ++index;
 const BenchmarkCase sample{index,trace_number(argv[5]),trace_number(argv[6]),
                            trace_number(argv[7]),trace_number(argv[8])};
 if(index==MEM_MODE_COUNT || sample.words<4 || sample.words>262144 ||
    (sample.words&(sample.words-1)) || !sample.operations || sample.operations>16384 ||
    sample.stride >= (index==MEM_MIXED ? sample.words/2 : sample.words))
  throw std::runtime_error("Invalid trace mode, buffer size, iteration count or stride");
 return sample;
}

int main(int argc,char** argv) try {
 const bool trace=argc==10 && std::string(argv[3])=="trace";
 if(!trace && (argc!=6 || (std::string(argv[3])!="smoke" && std::string(argv[3])!="sweep")))
  throw std::runtime_error("Usage: host XCLBIN PCI_BDF smoke|sweep REPETITIONS NEW_CSV\n"
                           "       host XCLBIN PCI_BDF trace MODE WORDS ITERATIONS STRIDE SEED NEW_CSV");
 const unsigned reps=trace ? 1 : trace_number(argv[4]);
 if(!reps || reps>10) throw std::runtime_error("Repetitions must be 1 to 10");
 const char* output=trace ? argv[9] : argv[5];
 if(std::filesystem::exists(output)) throw std::runtime_error("Refusing to overwrite CSV");
 const auto cases=trace ? std::vector<BenchmarkCase>{trace_case(argv)} :
                        benchmark_cases(std::string(argv[3])=="sweep");
 xrt::device device{std::string(argv[2])};
 xrt::xclbin image{std::string(argv[1])};
 const auto ips=image.get_ips("fpga_kernel:{fpga_kernel_1}");
 if(ips.size()!=1) throw std::runtime_error("Expected one benchmark compute unit");
 int bank=-1;
 for(const auto& arg:ips[0].get_args()) {
  if(arg.get_name()!="base0") continue;
  const auto mems=arg.get_mems();
  if(mems.size()!=1 || !mems[0].get_used())
   throw std::runtime_error("Expected one topology bank for base0");
  bank=mems[0].get_index();
 }
 if(bank<0) throw std::runtime_error("Missing topology bank for base0");

 const auto uuid=device.load_xclbin(image);
 xrt::ip ip(device,uuid,"fpga_kernel:{fpga_kernel_1}");
 if(ip.read_register(abi::SIGNATURE)!=abi::BENCHMARK_ID ||
    (ip.read_register(abi::COMMAND)&abi::BUSY))
  throw std::runtime_error("Unexpected or busy benchmark compute unit");

 std::ofstream csv(output);
 if(!csv) throw std::runtime_error("Cannot open CSV");
 csv<<"mode,words,operations,stride_words,seed,repetition,logical_reads,logical_writes,"
        "core_cycles,drain_cycles,checksum,memory_bank,buffer_address,status\n";
 for(const auto& c:cases) {
  constexpr auto guard_words=abi::GUARD/sizeof(uint32_t);
  const auto size=c.words+2*guard_words;
  xrt::bo bo(device,size*sizeof(uint32_t),xrt::bo::flags::normal,bank);
  InFlightGuard in_flight;
  const auto address=bo.address()+abi::GUARD;
  ip.write_register(abi::BASE0,uint32_t(address));
  ip.write_register(abi::BASE0+4,uint32_t(address>>32));
  for(unsigned rep=0;rep<reps;++rep) {
   const auto seed=c.seed+rep;
   std::vector<uint32_t> input(c.words+2*GUARD_WORDS);
   init_buffer(input.data(),c.words,seed,c.mode);
   std::vector<uint32_t> expected(size,0xa5a5a5a5u), observed(size);
   std::copy_n(input.data()+GUARD_WORDS,c.words,expected.data()+guard_words);
   bo.write(expected.data(),size*sizeof(uint32_t),0);
   bo.sync(XCL_BO_SYNC_BO_TO_DEVICE);
   const auto wanted=oracle(expected.data()+guard_words,c.words,c.operations,c.stride,seed,c.mode);
   ip.write_register(abi::WORDS,c.words);
   ip.write_register(abi::OPERATIONS,c.operations);
   ip.write_register(abi::STRIDE,c.stride);
   ip.write_register(abi::SEED,seed);
   ip.write_register(abi::MODE,c.mode);
   if(trace) {
    std::cout<<"RAMCAL_TRACE_READY mode="<<names[c.mode]<<" words="<<c.words
             <<" operations="<<c.operations<<" stride="<<c.stride<<" seed="<<seed
             <<" address="<<address<<" (type go after the single ILA is armed)"<<std::endl;
    std::string reply;
    if(!std::getline(std::cin,reply) || reply!="go")
     throw std::runtime_error("Trace cancelled before kernel launch");
   }
   const auto generation=ip.read_register(abi::GENERATION);
   in_flight.active=true;
   ip.write_register(abi::COMMAND,1);
   const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(60);
   uint32_t status;
   while(true) {
    status=ip.read_register(abi::COMMAND);
    if(ip.read_register(abi::GENERATION)==uint32_t(generation+1) &&
       (status&abi::DRAINED) && !(status&abi::BUSY)) break;
    if(std::chrono::steady_clock::now()>=deadline)
     throw std::runtime_error("Timed out waiting for benchmark drain");
    std::this_thread::sleep_for(std::chrono::milliseconds(1));
   }
   in_flight.active=false;
   auto counter=[&](unsigned offset) {
    return uint64_t(ip.read_register(offset)) | (uint64_t(ip.read_register(offset+4))<<32);
   };
   const auto core=counter(abi::CORE_CYCLES), drain=counter(abi::DRAIN_CYCLES);
   const auto checksum=ip.read_register(abi::CHECKSUM);
   if(trace && std::getenv("RAMCAL_TRACE_HOLD_READBACK")) {
    std::cout<<"RAMCAL_TRACE_DRAINED (type collect after capture completes)"<<std::endl;
    std::string reply;
    if(!std::getline(std::cin,reply) || reply!="collect")
     throw std::runtime_error("Trace cancelled before result collection");
   }
   bo.sync(XCL_BO_SYNC_BO_FROM_DEVICE);
   bo.read(observed.data(),size*sizeof(uint32_t),0);
   const auto reads=c.mode==MEM_READ4 ? 4ULL*c.operations :
       (c.mode==MEM_WORD_WRITE || c.mode==MEM_BYTE_WRITE ? 0ULL : c.operations);
   const auto writes=(c.mode==MEM_WORD_WRITE || c.mode==MEM_BYTE_WRITE ||
                      c.mode==MEM_MIXED) ? c.operations : 0u;
   const bool pass=!(status&abi::ERROR) && core && drain>=core &&
       wanted==checksum && expected==observed;
   csv<<names[c.mode]<<','<<c.words<<','<<c.operations<<','<<c.stride<<','<<seed<<','
      <<rep<<','<<reads<<','<<writes<<','<<core<<','<<drain<<','<<checksum<<','<<bank
      <<','<<address<<','<<(pass?"pass":"fail")<<std::endl;
   if(!csv) throw std::runtime_error("Cannot write benchmark CSV");
   if(!pass) throw std::runtime_error(std::string("Benchmark verification failed: ")+names[c.mode]);
   std::cout<<"PASS "<<names[c.mode]<<" words="<<c.words<<" stride="<<c.stride
            <<" rep="<<rep<<" core="<<core<<" drain="<<drain<<'\n';
  }
 }
 return 0;
} catch(const std::exception& error) {
 std::cerr<<error.what()<<'\n';
 return 1;
}
