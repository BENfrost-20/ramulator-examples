import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fpga.calibration.benchmark.ila import probes


def sample(tap, board="xcu55c", memory=None, **values):
    edge = 0
    offset = 0
    for field, width in probes.fields(tap, board, memory):
        edge |= values.get(field, int(field == "resetn")) << offset
        offset += width
    return edge


class ILATests(unittest.TestCase):
    def test_decode_csv_with_stall_and_four_byte_strobes(self):
        tap = "a"
        rows = [
            (sample(tap), 0),
            (sample(tap, awvalid=1), 1),
            (sample(tap, awvalid=1, awready=1, awaddr=0x123456789,
                    wvalid=1, wready=1, wlast=1, wstrb=8), 1),
            (sample(tap, bvalid=1, bready=1), 0),
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "trace.csv"
            with path.open("w", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("Sample in Buffer", "path/ramcal_a_axi[174:0]", "path/ramcal_a_trigger"))
                writer.writerow(("Radix", "HEX", "BINARY"))
                for i, (edge, trigger) in enumerate(rows):
                    writer.writerow((i, f"{edge:x}", trigger))
            trace, summary = probes.decode(tap, probes.csv_samples(tap, path))
        self.assertEqual(trace[0], {"cycle": 1, "stalls": ["aw"]})
        self.assertEqual(trace[1]["aw"]["addr"], 0x123456789)
        self.assertEqual(trace[1]["w"]["strb"], 8)
        self.assertEqual(summary["peak_outstanding_at_tap"], {"read": 0, "write": 1})
        self.assertEqual(summary["outstanding_at_window_end"], {"read": 0, "write": 0})

    def test_reports_incomplete_window_and_parallel_read_depth(self):
        tap = "c"
        rows = (
            (0, sample(tap), 0),
            (1, sample(tap, arvalid=1, arready=1, araddr=0x123456789, arsize=5), 1),
            (2, sample(tap, arvalid=1, arready=1, araddr=0x1234567a0, arsize=5), 1),
            (3, sample(tap, rvalid=1, rready=1, rlast=1), 0),
        )
        trace, summary = probes.decode(tap, rows)
        self.assertEqual(trace[0]["ar"]["size"], 5)
        self.assertEqual(summary["peak_outstanding_at_tap"]["read"], 2)
        self.assertEqual(summary["outstanding_at_window_end"]["read"], 1)

    def test_u280_hbm_address_and_frame_widths(self):
        self.assertEqual(dict(probes.fields("c", "xcu280", "hbm"))["araddr"], 33)
        self.assertEqual(probes.probe_width("c", "xcu280", "hbm"), 672)
        self.assertEqual(probes.probe_width("c", "xcu55c", "hbm"), 682)

    def test_generated_probe_and_cdc_widths_match_preflight(self):
        for board, memory, expected in (("xcu55c", "hbm", 682), ("xcu280", "hbm", 672),
                                        ("xcu280", "ddr", 882), ("xcu250", "ddr", 882)):
            for tap in ("a", "c"):
                with self.subTest(board=board, memory=memory, tap=tap):
                    fields = probes.fields(tap, board, memory)
                    pins = {name: name for name, _ in fields}
                    module = ("fpga_kernel" if tap == "a" else
                              ("bd_85ad" if memory == "hbm" else "memory_imp_sample"))
                    rtl = (f"module {module};\n"
                           "input aclk1;\ninput ramcal_debug_clk;\nendmodule\n")
                    with patch.object(probes, "bindings", return_value=("sample_clk", pins)):
                        wrapper = probes.instrument(tap, rtl, board, memory)
                    width = 175 if tap == "a" else expected
                    self.assertEqual(probes.validate_probe_width(tap, wrapper, board, memory, width), width)
                    with self.assertRaisesRegex(ValueError, "width mismatch"):
                        probes.validate_probe_width(tap, wrapper, board, memory, width + 1)
                    if tap == "c":
                        bad = wrapper.replace(f"[{width-1}:0]", f"[{width}:0]")
                        with self.assertRaisesRegex(ValueError, "width mismatch"):
                            probes.validate_probe_width(tap, bad, board, memory, width)

    def test_controller_frames_preserve_cycles_and_reject_overflow(self):
        for board, memory in (("xcu55c", "hbm"), ("xcu280", "hbm"),
                              ("xcu280", "ddr"), ("xcu250", "ddr")):
            with self.subTest(board=board, memory=memory):
                width = sum(bits for _, bits in probes.fields("c", board, memory))
                cycles_per_frame = probes.C_FRAME_SAMPLES
                valid = 1 << ((width + 1) * cycles_per_frame)
                idle = sample("c", board, memory)
                request = sample("c", board, memory, arvalid=1, arready=1, araddr=0x123) | 1 << width
                response = sample("c", board, memory, rvalid=1, rready=1, rlast=1)

                def pack(samples):
                    return valid | sum(value << (i * (width + 1))
                                       for i, value in enumerate(samples))

                frames = [(0, pack([idle] * 4 + [request]), 1),
                          (1, 0, 0),
                          (2, pack([idle, idle, response, idle, idle]), 0)]
                rows, summary = probes.decode("c", probes.unpack_frames(frames, board, memory), board, memory)
                self.assertEqual([row["cycle"] for row in rows], [4, 7])
                self.assertEqual(summary["completed_read_bursts"], 1)
                with self.assertRaisesRegex(ValueError, "FIFO overflowed"):
                    list(probes.unpack_frames(frames + [(3, valid << 1, 0)], board, memory))

    def test_rejects_activity_already_in_progress(self):
        with self.assertRaisesRegex(ValueError, "before the trigger"):
            probes.decode("a", (
                (0, sample("a", rvalid=1), 0),
                (1, sample("a", arvalid=1), 1),
            ))


if __name__ == "__main__":
    unittest.main()
