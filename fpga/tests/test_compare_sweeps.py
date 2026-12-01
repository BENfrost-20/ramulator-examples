import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fpga.calibration.results.compare_sweeps import compare_base_ila


class BaseIlaSweepTest(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base, self.ila = (Path(work.name) / label for label in ("base", "ila"))
        for path in (self.base, self.ila):
            path.mkdir()
        self.base_samples = [(11, 100, 110), (12, 120, 130), (13, 105, 115)]
        self.ila_samples = [(11, 112, 123), (12, 115, 128), (14, 121, 134)]
        self.write_capture(self.base, self.base_samples)
        self.write_capture(self.ila, self.ila_samples)

    def write_capture(self, path, samples, resource="DDR[0]", checksum=123, status="pass"):
        manifest = {
            "board": "xcu280", "target": "hw", "case": "memory_benchmark",
            "kernel_clock_mhz": 100, "memory": {"m_axi_0": resource},
            "rtl_source_sha256": {f"fpga/calibration/benchmark/memory_benchmark.{ext}": ext
                                  for ext in ("c", "h")},
        }
        if path == self.ila:
            manifest["ila_files_sha256"] = {"fpga_kernel.ltx": "test"}
        (path / "manifest.json").write_text(json.dumps(manifest))
        with (path / "sweep.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(("mode", "words", "operations", "stride_words", "seed", "repetition",
                             "logical_reads", "logical_writes", "core_cycles", "drain_cycles",
                             "checksum", "status"))
            for rep, (seed, core, drain) in enumerate(samples):
                writer.writerow(("repeat", 4096, 4, 0, seed, rep, 4, 0, core, drain, checksum, status))

    def test_seed_paired_core_and_drain_statistics_allow_jitter(self):
        core, drain = compare_base_ila(self.base, self.ila)
        self.assertEqual(core[4:8], ("core_cycles", 2, 1, 1))
        self.assertEqual(core[8:17], (100, 110, 120, 112, 113.5, 115, -5, 3.5, 12))
        self.assertAlmostEqual(core[17], -100 * 5 / 120)
        self.assertEqual(drain[4:8], ("drain_cycles", 2, 1, 1))
        self.assertEqual(drain[14:17], (-2, 5.5, 13))

    def test_bank_mismatch_is_rejected(self):
        self.write_capture(self.ila, self.ila_samples, resource="DDR[1]")
        with self.assertRaisesRegex(ValueError, "disagree on memory"):
            list(compare_base_ila(self.base, self.ila))

    def test_checksum_or_failed_result_is_rejected(self):
        for checksum, status, message in ((777, "pass", "checksum differs"),
                                          (123, "fail", "invalid, failed")):
            with self.subTest(status=status):
                self.write_capture(self.ila, self.ila_samples, checksum=checksum, status=status)
                with self.assertRaisesRegex(ValueError, message):
                    list(compare_base_ila(self.base, self.ila))

    def test_no_shared_seeds_is_rejected(self):
        self.write_capture(self.ila, [(22, 100, 110)])
        with self.assertRaisesRegex(ValueError, "No shared seeds"):
            list(compare_base_ila(self.base, self.ila))


if __name__ == "__main__":
    unittest.main()
