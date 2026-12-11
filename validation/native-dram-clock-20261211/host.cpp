#define __BAMBU_IPC_ENTITY MDPI_ENTITY_DRIVER
#include <mdpi/mdpi_driver.h>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <vector>
#include "oracle.h"

int main(int argc, char **argv)
{
    if (argc != 8) return 2;
    const auto get = [&](unsigned i) { return std::stoull(argv[i]); };
    const unsigned words = get(1), operations = get(2), stride = get(3);
    const unsigned seed = get(4), mode = get(5);
    const uint64_t base = get(6), bank_base = get(7);
    if (base < bank_base + GUARD_WORDS * sizeof(uint32_t)) return 3;
    std::vector<uint32_t> data(words + 2 * GUARD_WORDS);
    init_buffer(data.data(), words, seed, mode);
    auto expected = data;
    const auto checksum = oracle(expected.data() + GUARD_WORDS, words, operations, stride, seed, mode);
    __m_memmap_init(MDPI_MEMMAP_DEVICE);
    if (__m_memmap(base - bank_base - GUARD_WORDS * sizeof(uint32_t),
                   data.data(), data.size() * sizeof(uint32_t))) return 5;
    __m_interface_mem_ramulator(10.0, 1);
    __m_sim_start();
    const auto result = __m_sim_end();
    __m_interface_fini();
    if (result || expected != data) {
        std::cerr << "MDPI status, written data or guards differ from the original oracle\n";
        return 6;
    }
    std::cout << "HOST_ORACLE_PASS checksum=" << checksum << '\n';
    return 0;
}
