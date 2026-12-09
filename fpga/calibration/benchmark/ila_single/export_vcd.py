"""Export the sampled signals of a qualified U55C single-ILA repeat capture."""
import argparse
from hashlib import sha256
from pathlib import Path

from . import decode


AXI_BITS = (
    "a_rlast", "a_rready", "a_rvalid", "a_arready", "a_arvalid",
    "a_write_activity", "a_resetn",
)
OTHER_SIGNALS = ("a_ar_marker", "c_ar_seen", "c_r_seen", "c_invalid")
SIGNALS = (*AXI_BITS, *OTHER_SIGNALS)
SAMPLE_PERIOD_NS = 10
IDS = "abcdefghijk"


def export(capture_csv, output):
    samples = list(decode.capture(capture_csv))
    decode.pair_samples(samples)
    source_digest = sha256(capture_csv.read_bytes()).hexdigest()

    with output.open("x", encoding="ascii", newline="\n") as stream:
        stream.write(
            "$timescale 1 ns $end\n"
            "$comment Source Vivado ILA CSV SHA256 " + source_digest + " $end\n"
            "$comment t=0 is CSV buffer sample 0. Sample interval: 10 ns "
            "(100 MHz constrained kernel clock; frequency not measured). "
            "First trigger: sample 16. Values are held between samples. $end\n"
            "$comment c_ar_seen and c_r_seen are CDC notifications on the "
            "kernel timebase. Native HBM AXI event times are unavailable. $end\n"
            "$scope module u55c_single_ila $end\n"
        )
        for code, name in zip(IDS, SIGNALS):
            stream.write(f"$var wire 1 {code} {name} $end\n")
        stream.write("$upscope $end\n$enddefinitions $end\n")
        previous = (None,) * len(SIGNALS)
        for sample_index, (axi, *flags) in enumerate(samples):
            values = tuple((axi >> bit) & 1 for bit in range(len(AXI_BITS))) + tuple(flags)
            stream.write(f"#{sample_index * SAMPLE_PERIOD_NS}\n")
            for code, old, new in zip(IDS, previous, values):
                if old != new:
                    stream.write(f"{new}{code}\n")
            previous = values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture_csv", type=Path)
    parser.add_argument("output_vcd", type=Path)
    args = parser.parse_args()
    export(args.capture_csv, args.output_vcd)


if __name__ == "__main__":
    main()
