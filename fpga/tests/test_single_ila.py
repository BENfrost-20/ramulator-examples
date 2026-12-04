from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fpga.calibration.benchmark.ila_single import decode, instrument


class SingleILATests(unittest.TestCase):
    def samples(self):
        rows = [(64, 0, 0, 0, 0)] * 1024
        for start in range(16, 136, 30):
            rows[start] = (88, 1, 0, 0, 0)
            rows[start + 8] = (64, 0, 1, 0, 0)
            rows[start + 20] = (64, 0, 0, 1, 0)
            rows[start + 24] = (71, 0, 0, 0, 0)
        return rows

    def test_decodes_full_vivado_csv_and_applies_delay_signs(self):
        rows = self.samples()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "single.csv"
            with path.open("w") as stream:
                stream.write("Sample in Buffer," + ",".join("scope/" + name for name in decode.COLUMNS) + "\n")
                stream.write("Radix - UNSIGNED,HEX,HEX,HEX,HEX,HEX\n")
                for i, (a, *flags) in enumerate(rows):
                    stream.write(",".join([str(i), f"{a:x}", *map(str, flags)]) + "\n")
            result = decode.summarize(decode.capture(path), {
                "d_AR": [2, 3], "d_R": [2.5, 3.5], "evidence": "test fixture",
            })
        self.assertEqual(result["raw_means"], {"request": 8, "response": 4})
        self.assertEqual(result["corrected_mean_intervals"], {
            "request": [5, 6], "response": [6.5, 7.5], "sum": [11.5, 13.5],
        })

    def test_rejects_missed_event_backpressure_and_invalid_cdc(self):
        for index, replacement, reason in (
            (24, (64, 0, 0, 0, 0), "four events"),
            (40, (69, 0, 0, 0, 0), "stalled"),
            (30, (64, 0, 0, 0, 1), "event error"),
        ):
            with self.subTest(index=index):
                rows = self.samples()
                rows[index] = replacement
                with self.assertRaisesRegex(ValueError, reason):
                    decode.summarize(rows)

    def test_rejects_unpaired_response(self):
        rows = self.samples()
        rows[22], rows[36] = rows[36], rows[22]
        with self.assertRaisesRegex(ValueError, "ordering"):
            decode.summarize(rows)

    def test_inserts_one_ila_at_a_and_only_the_cdc_at_c(self):
        pins = {name: name for name, _ in instrument.probes.fields("c")}
        with patch.object(instrument.probes, "bindings", return_value=("c_clk", pins)):
            a = instrument.instrument("a", "module fpga_kernel;\nendmodule\n")
            c = instrument.instrument("c", "module bd_85ad;\ninput aclk1;\nendmodule\n")
            self.assertEqual(a, instrument.instrument("a", a))
            self.assertEqual(c, instrument.instrument("c", c))
        self.assertIn("ramcal_single_ila_i", a)
        self.assertRegex(a, r"(?s)ramcal_single_axi = \{\s*ap_rst_n,.*m_axi_0_arvalid,\s*"
                            r"m_axi_0_arready, m_axi_0_rvalid, m_axi_0_rready, m_axi_0_rlast\};")
        self.assertIn("ramcal_single_events_i", c)
        self.assertNotIn("ramcal_single_ila_i", c)


if __name__ == "__main__":
    unittest.main()
