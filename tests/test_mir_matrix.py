import unittest

from rattlec.atomic_ir import lower
from rattlec.extract import explore
from tools.mir_matrix import MATRIX, PAIRS, compare, render, source


class MatrixTest(unittest.TestCase):
    def test_all_distinct_source_pairs(self):
        self.assertEqual(len({frozenset(pair) for pair in MATRIX}), 105)
        for pair in MATRIX:
            with self.subTest(pair=pair):
                text = render(pair)
                if pair in PAIRS:
                    self.assertEqual(text, source(pair).read_text())
                ir = lower(text)
                for bound in (2, 4, 8):
                    compare(pair, bound, explore(ir, modulus=bound))
