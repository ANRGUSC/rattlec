"""Print the frozen vector table using Rattle2Rust's diverse/specifications.py.

For regeneration only. See docs/corpus.md for the revision and environment.
"""
from pathlib import Path
import re

import specifications
import z3


def generate():
    maximum = 2**32 - 1
    vectors = [
        (0, 0, 0), (1, 0, 1), (2, 1, 0), (7, 8, 16),
        (16, 3, 0), (32, 16, 2), (63, 61, 4), (64, 5, 48),
        (127, 129, 1), (128, 128, 255), (255, 0, 127), (1023, 255, 1024),
        (0x7FFFFFFF, 0, 0x80000000), (0x80000000, 0xFFFF, 7),
        (maximum, maximum, maximum), (0xFF037F80, 0x023081AB, 0x2001),
    ]
    print("name", *(",".join(map(str, v)) for v in vectors), sep="\t")
    for source in sorted(Path(__file__).parent.glob("*.rt")):
        spec = getattr(specifications, source.stem)
        for name in re.findall(r"pub fn app_(\w+)\(", source.read_text()):
            expected = []
            for vector in vectors:
                term = spec(name, *(z3.BitVecVal(n, 32) for n in vector))
                expected.append(z3.simplify(term).as_long())
            print(name, *expected, sep="\t")


if __name__ == "__main__":
    generate()
