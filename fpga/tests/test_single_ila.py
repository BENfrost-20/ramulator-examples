from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fpga.calibration.benchmark.ila_single import decode, instrument, suite_trace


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

    def test_ddr_timestamps_take_the_board_specific_kernel_clock(self):
        source = """module bd_b35e(aclk,aclk4);
  input aclk;
  input aclk4;
  memory_imp_abc memory(.example(1'b0));
endmodule
module memory_imp_abc(example);
  input example;
endmodule
"""
        pins = {name: name for name, _ in instrument.probes.fields("c", "xcu280", "ddr")}
        with patch.object(instrument.probes, "bindings", return_value=("ui_clk", pins)):
            for board, upstream in (("xcu280", "aclk"), ("xcu250", "aclk4")):
                with self.subTest(board=board):
                    patched = instrument.instrument("c", source, True, board, "ddr")
                    self.assertIn(f".ramcal_debug_clk({upstream})", patched)
                    self.assertIn(".c_clk(ui_clk), .c_resetn(resetn), .a_clk(ramcal_debug_clk)", patched)
                    self.assertEqual(patched.count("ramcal_timestamp_events ramcal_single_events_i"), 1)
                    self.assertEqual(instrument.instrument("c", patched, True, board, "ddr"), patched)

    def test_rearm_enabled_for_ddr_suites_and_disabled_for_hbm(self):
        ddr = """module bd_b35e(aclk,aclk4);
  input aclk;
  input aclk4;
  memory_imp_abc memory(.example(1'b0));
endmodule
module memory_imp_abc(example);
  input example;
endmodule
"""
        for board in ("xcu250", "xcu280"):
            pins = {name: name for name, _ in instrument.probes.fields("c", board, "ddr")}
            with self.subTest(board=board), patch.object(
                    instrument.probes, "bindings", return_value=("ui_clk", pins)):
                result = instrument.instrument("c", ddr, True, board, "ddr", True)
                self.assertIn("ramcal_suite_events #(.REARM(1))", result)
        hbm = "module bd_85ad;\ninput aclk1;\nendmodule\n"
        pins = {name: name for name, _ in instrument.probes.fields("c", "xcu280", "hbm")}
        with patch.object(instrument.probes, "bindings", return_value=("c_clk", pins)):
            result = instrument.instrument("c", hbm, True, "xcu280", "hbm", True)
            self.assertIn("ramcal_suite_events ramcal_single_events_i", result)
            self.assertNotIn(".REARM(1)", result)

    def test_suite_write_only_captures_independent_channels_and_native_timestamps(self):
        fields = instrument.probes.suite_a_fields()

        def pack(**state):
            word = 0
            for name, width in reversed(fields):
                word = (word << width) | state.get(name, int(name == "resetn"))
            return word

        rows = [[pack(), 0, 0, 0, 0, 0, 0] for _ in range(suite_trace.SAMPLE_COUNT)]
        rows[384][1] = 1
        rows[410][0] = pack(awvalid=1, awready=1, awaddr=0x80000000,
                            wvalid=1, wready=1, wlast=1, wdata=42, wstrb=1)
        rows[470][0] = pack(bvalid=1, bready=1)
        for row in rows[471:]:
            row[0] = pack(drain_done=1)

        def frame(start, native_cycle, flags=0, last_write=0, marker=0):
            word = native_cycle | (flags << 16) | (last_write << 22) | (marker << 23)
            rows[start][3] = 1
            for i in range(suite_trace.FRAME_SYMBOLS):
                rows[start + i][4:6] = [(word >> (2 * i)) & 1, (word >> (2 * i + 1)) & 1]

        frame(340, 65500, marker=1)
        frame(460, 12, flags=0b01100, last_write=1)
        frame(480, 70, flags=0b10000)
        frame(750, 950, marker=1)
        host = dict(mode="byte-write", logical_reads=0, logical_writes=1, core_cycles=79, drain_cycles=87)
        result = suite_trace.summarize(rows, host, (10, 20 / 9))
        self.assertEqual(result["counts"]["C"], dict(ar=0, r=0, aw=1, w=1, b=1))
        self.assertEqual(result["C"][1], dict(cycle=65548, channel="w", wlast=1))
        self.assertEqual(result["A"][1]["wstrb"], 1)
        rows[512][6] = 1
        with self.assertRaisesRegex(ValueError, "overflow"):
            suite_trace.summarize(rows, host, (10, 20 / 9))


if __name__ == "__main__":
    unittest.main()
