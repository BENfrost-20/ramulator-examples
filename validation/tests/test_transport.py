"""Regression tests for the isolated A/C timing estimator."""

from copy import deepcopy
import unittest

from validation.transport import analyze_transport


def request(addr, size, tag):
    return {"addr": addr, "size": size, "id": tag, "len": 0}


def response(tag):
    return {"id": tag, "last": 1, "resp": 0}


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.config = {
            "window_id": "synthetic-100-450",
            "alignment_id": "fixture-offset",
            "uncertainty_ps": "500",
            "c_to_a_offset_bytes": 0x1000,
            "a": {"period_ps": "10000", "origin_ps": "0", "data_bytes": 4},
            "c": {"period_ps": "20000/9", "origin_ps": "1000", "data_bytes": 32},
        }
        self.a = [
            {"cycle": 4, "ar": request(0x1004, 2, 1)},
            {"cycle": 9, "r": response(1)},
            {"cycle": 12, "w": {"last": 1, "strb": 0xf}},
            {"cycle": 13, "aw": request(0x1004, 2, 2)},
            {"cycle": 20, "b": response(2)},
        ]
        self.c = [
            {"cycle": 18, "ar": request(0, 5, 7)},
            {"cycle": 36, "r": response(7)},
            {"cycle": 54, "w": {"last": 1, "strb": 0xf0}},
            {"cycle": 63, "aw": request(0, 5, 4)},
            {"cycle": 81, "b": response(4)},
        ]

    def analyze(self):
        return analyze_transport(self.a, self.c, self.config)

    def test_known_four_delays_with_widening_and_w_before_aw(self):
        result = self.analyze()
        self.assertEqual(result["nominal_estimates_ns"], {
            "read_forward": 1, "read_return": 9, "write_forward": 11, "write_return": 19,
        })
        self.assertEqual(result["metrics_ns"]["w_forward"]["p50"], 1)
        self.assertEqual(result["samples"][0]["c_byte_interval_in_a"], [0x1000, 0x1020])

    def test_response_valid_is_earlier_than_handshake_when_stalled(self):
        self.c.insert(1, {"cycle": 35, "stalls": ["r"]})
        result = self.analyze()
        self.assertEqual(result["samples"][0]["c_cycles"]["response"],
                         {"valid": 35, "accepted": 36})
        self.assertAlmostEqual(result["samples"][0]["delays_ns"]["read_return"], 101 / 9)
        self.assertIsNone(result["nominal_estimates_ns"]["read_return"])
        self.assertEqual(result["exclusion_counts"], {"backpressure": 1})
        self.assertEqual(result["nominal_estimates_ns"]["write_forward"], 11)

    def test_gap_in_a_stall_is_rejected(self):
        self.c.insert(1, {"cycle": 34, "stalls": ["r"]})
        with self.assertRaisesRegex(ValueError, "Gap inside"):
            self.analyze()

    def test_out_of_order_responses_are_rejected(self):
        self.a[1:1] = [
            {"cycle": 5, "ar": request(0x1004, 2, 3)},
            {"cycle": 8, "r": response(3)},
        ]
        with self.assertRaisesRegex(ValueError, "Ambiguous response order"):
            self.analyze()

    def test_in_order_overlap_is_rejected(self):
        self.a.insert(1, {"cycle": 5, "ar": request(0x1004, 2, 3)})
        self.a.insert(3, {"cycle": 10, "r": response(3)})
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            self.analyze()

    def test_incomplete_trace_is_rejected(self):
        self.c.pop()
        with self.assertRaisesRegex(ValueError, "outstanding/incomplete"):
            self.analyze()

    def test_mask_or_address_mismatch_is_rejected(self):
        self.c[2]["w"]["strb"] = 0xf
        with self.assertRaisesRegex(ValueError, "byte masks differ"):
            self.analyze()

    def test_negative_delay_outside_uncertainty_is_rejected(self):
        self.config["c"]["origin_ps"] = "-4000"
        with self.assertRaisesRegex(ValueError, "outside timebase uncertainty"):
            self.analyze()

    def test_small_negative_delay_is_excluded_without_clamping(self):
        self.config["c"]["origin_ps"] = "-250"
        result = self.analyze()
        self.assertEqual(result["samples"][0]["delays_ns"]["read_forward"], -0.25)
        self.assertIsNone(result["nominal_estimates_ns"]["read_forward"])
        self.assertEqual(result["exclusion_counts"],
                         {"negative_within_alignment_uncertainty": 2})

    def test_write_forward_uses_maximum_of_the_two_medians(self):
        a_write = deepcopy(self.a[2:])
        c_write = deepcopy(self.c[2:])
        for edge in a_write:
            edge["cycle"] += 20
        for edge in c_write:
            edge["cycle"] += 90
        c_write[0]["cycle"] += 9
        c_write[1]["cycle"] -= 4
        c_write[:2] = sorted(c_write[:2], key=lambda edge: edge["cycle"])
        self.a.extend(a_write)
        self.c.extend(c_write)
        result = self.analyze()
        self.assertEqual(result["metrics_ns"]["w_forward"]["p50"], 11)
        self.assertEqual(result["nominal_estimates_ns"]["write_forward"], 11)


if __name__ == "__main__":
    unittest.main()
