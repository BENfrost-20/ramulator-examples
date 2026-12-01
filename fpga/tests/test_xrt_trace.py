from decimal import Decimal
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fpga.calibration.benchmark.xrt_trace.paired import (
    KERNEL_MONITOR, intervals, isolated_pairs, trace_monitors,
)


HBM_MONITOR = "memory_subsystem/AXI_00-HBM[0]"


class XrtTraceTests(unittest.TestCase):
    def test_require_two_trace_enabled_monitors(self):
        layout = {"m_debug_ip_data": [
            {"m_name": KERNEL_MONITOR, "m_type": "AXI_MM_MONITOR", "m_properties": "17"},
            {"m_name": HBM_MONITOR, "m_type": "AXI_MM_MONITOR", "m_properties": "1"},
        ]}
        monitors = trace_monitors(layout)
        self.assertEqual(monitors["kernel_monitor"], KERNEL_MONITOR)
        self.assertEqual(monitors["memory_monitor_candidate"], HBM_MONITOR)
        layout["m_debug_ip_data"][1]["m_properties"] = "16"
        with self.assertRaisesRegex(ValueError, "trace-enabled"):
            trace_monitors(layout)

    def test_pair_isolated_intervals_and_exclude_host_dma(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "device_trace_0.csv"
            rows = [
                ["HEADER"], ["VTF File Type", "1"], ["Resolution", "ms"],
                ["STRUCTURE"], ["Group_Start", "test-device"],
            ]
            for name, bucket in ((KERNEL_MONITOR, 1), (HBM_MONITOR, 3)):
                rows += [
                    ["Group_Start", name, "Data Transfers over " + name],
                    ["Static_Row", bucket, "Read Channel", ""],
                    ["Static_Row", bucket + 1, "Write Channel", ""],
                    ["Group_End", name],
                ]
            rows += [["Group_End", "test-device"], ["MAPPING"], ["EVENTS"]]
            rows += [
                [1, 0, "0.000010", 4, "KERNEL_WRITE", 0],
                [2, 1, "0.000030", 4, "KERNEL_WRITE", 0],
                [3, 0, "0.000100", 1, "KERNEL_READ", 0],
                [4, 0, "0.000140", 3, "KERNEL_READ", 0],
                [5, 4, "0.000270", 3, "KERNEL_READ", 0],
                [6, 3, "0.000340", 1, "KERNEL_READ", 0],
                [7, 0, "0.000400", 2, "KERNEL_WRITE", 0],
                [8, 0, "0.000460", 4, "KERNEL_WRITE", 0],
                [9, 8, "0.000490", 4, "KERNEL_WRITE", 0],
                [10, 7, "0.000550", 2, "KERNEL_WRITE", 0],
                [11, 0, "0.000600", 3, "KERNEL_READ", 0],
                [12, 11, "0.000620", 3, "KERNEL_READ", 0],
                ["DEPENDENCIES"],
            ]
            with path.open("w", newline="") as stream:
                csv.writer(stream).writerows(rows)
            events = intervals(path, {"a": KERNEL_MONITOR, "c": HBM_MONITOR})
        host = {"logical_reads": "1", "logical_writes": "1"}
        measurements = isolated_pairs(events, host, Decimal(5), Decimal(2))
        self.assertEqual([row[6:10] for row in measurements],
                         [(45, 65, 130, 240), (65, 55, 30, 150)])
        with self.assertRaisesRegex(ValueError, "count differs"):
            isolated_pairs(events, dict(host, logical_reads="2"), Decimal(5), Decimal(2))
        events["c", "read"].append((Decimal(200), Decimal(280)))
        with self.assertRaisesRegex(ValueError, "non-overlapping"):
            isolated_pairs(events, host, Decimal(5), Decimal(2))
