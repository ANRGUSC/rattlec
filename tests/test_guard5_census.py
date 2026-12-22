import copy
from pathlib import Path
import tempfile
import unittest

from tools.guard_census import census, compare


class CensusTests(unittest.TestCase):
    def test_errors_and_missing_rows_are_visible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "good.rt").write_text("fn f() requires { true } requires { true } always { false } {}")
            (root / "bad.rt").write_text("fn f() requires { true ")
            report = census(root, ["good.rt", "bad.rt"])
        self.assertEqual(report["entries"], 2)
        self.assertEqual(report["with_runtime"], 1)
        self.assertIn("bad.rt", report["errors"])
        self.assertEqual(report["counts"]["always"]["proof-only"], 1)
        self.assertEqual(report["counts"]["requires"]["runtime"], 2)
        other = copy.deepcopy(report)
        rows = other["files"]["good.rt"]["clauses"]
        rows.pop(0)
        rows[0]["status"] = "proof-only"
        change = compare(report, other)
        self.assertEqual(len(change["disappeared"]), 1)
        self.assertEqual(len(change["lost"]), 2)
        self.assertEqual(len(compare(other, report)["gained"]), 2)
        other["files"]["good.rt"]["sha256"] = "different"
        with self.assertRaisesRegex(ValueError, "different source"):
            compare(report, other)
