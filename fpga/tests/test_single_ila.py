from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fpga.calibration.benchmark.ila_single import instrument, suite_trace


class SingleILATests(unittest.TestCase):
    def test_capture_reads_native_suite_columns_and_rejects_missing_samples(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "single.csv"
            lines = [
                "Sample in Buffer," + ",".join("scope/" + name for name in suite_trace.COLUMNS),
                "Radix - UNSIGNED,HEX,HEX,HEX,HEX,HEX,HEX,HEX",
                "0,a,1,1,0,1,0,0",
                "1,b,0,0,0,0,1,0",
            ]
            path.write_text("\n".join(lines))
            self.assertEqual(list(suite_trace.capture(path)),
                             [(10, 1, 1, 0, 1, 0, 0), (11, 0, 0, 0, 0, 1, 0)])
            path.write_text("\n".join([*lines[:3], lines[3].replace("1,b", "2,b")]))
            with self.assertRaisesRegex(ValueError, "contiguous"):
                list(suite_trace.capture(path))

    def test_inserts_one_ila_at_a_and_triggers_on_benchmark_start(self):
        fields = dict(instrument.probes.suite_a_fields())
        payload = "".join(f"wire [{fields[n] - 1}:0] m_axi_0_{n};\n"
                          for n in ("awaddr", "araddr", "wdata", "wstrb"))
        rtl = f"module fpga_kernel;\n{payload} control c(.start_core(start_core), .drain_done());\nendmodule\n"
        pins = {name: "m_axi_0_" + name for name in fields}
        with patch.object(instrument.probes, "bindings", return_value=("ap_clk", pins)):
            result = instrument.instrument("a", rtl)
            self.assertEqual(result, instrument.instrument("a", result))
        self.assertIn("ap_rst_n && start_core", result)
        self.assertIn(".drain_done(ramcal_suite_drained)", result)
        self.assertEqual(result.count("ramcal_single_ila ramcal_single_ila_i"), 1)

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
                    patched = instrument.instrument("c", source, board, "ddr")
                    self.assertIn(f".ramcal_debug_clk({upstream})", patched)
                    self.assertIn(".c_clk(ui_clk), .c_resetn(resetn), .a_clk(ramcal_debug_clk)", patched)
                    self.assertEqual(patched.count("ramcal_suite_events #(.REARM(1)) ramcal_single_events_i"), 1)
                    self.assertEqual(instrument.instrument("c", patched, board, "ddr"), patched)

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
                result = instrument.instrument("c", ddr, board, "ddr")
                self.assertIn("ramcal_suite_events #(.REARM(1))", result)
        hbm = "module bd_85ad;\ninput aclk1;\nendmodule\n"
        pins = {name: name for name, _ in instrument.probes.fields("c", "xcu280", "hbm")}
        with patch.object(instrument.probes, "bindings", return_value=("c_clk", pins)):
            result = instrument.instrument("c", hbm, "xcu280", "hbm")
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
