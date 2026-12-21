import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import batched


def reference(node):
    if isinstance(node, ast.Constant):
        return node.value
    assert isinstance(node, ast.BinOp)
    left, right = reference(node.left), reference(node.right)
    return {ast.Add: left + right, ast.BitXor: left ^ right,
            ast.BitOr: left | right}[type(node.op)]


class Batched(unittest.TestCase):
    def test_frozen_sample(self):
        rows = list(batched.sample(7919, 10000))
        self.assertEqual(len({row["expr"] for row in rows}), 10000)
        self.assertEqual(rows[:20], list(batched.sample(7919, 20)))
        self.assertNotEqual(rows[:20], list(batched.sample(7920, 20)))
        for row in rows:
            self.assertEqual(reference(ast.parse(row["expr"], mode="eval").body),
                             row["expected"])
            self.assertTrue(0 <= row["expected"] <= 88)

    def test_malformed_results(self):
        rows = list(batched.sample(7919, 2))
        self.assertEqual(batched.compare(rows, "0 15\n1 9\n"), [])
        self.assertEqual(len(batched.compare(rows, "1 9\n0 15\n")), 2)
        self.assertEqual(len(batched.compare(rows, "0 15\n1 10\n")), 1)
        with self.assertRaises(ValueError):
            batched.compare(rows, "0 15\n")

    def test_partial_batch_and_joint_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = ["batched", "--count", "3", "--batch", "2", "--out", tmp]
            outputs = ["0 15\n1 9\n"] * 2 + ["2 99\n"] * 2
            with (patch("sys.argv", argv), patch.object(batched, "_toolchain"),
                  patch.object(batched, "check", side_effect=outputs) as check,
                  redirect_stdout(io.StringIO()), self.assertRaises(SystemExit)):
                batched.main()
            self.assertEqual(check.call_count, 4)
            self.assertEqual(json.loads((Path(tmp) / "report.json").read_text())["matched"], 2)
            self.assertIn("show(2, joined(8));", (Path(tmp) / "failed-2.rt").read_text())

    def test_missing_oracle_is_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            with (patch("sys.argv", ["batched", "--count", "1", "--out", tmp]),
                  patch.object(batched, "_toolchain"), redirect_stdout(io.StringIO()),
                  patch.object(batched, "check", side_effect=[OSError("absent"), "0 15\n"]),
                  self.assertRaises(SystemExit)):
                batched.main()
            self.assertEqual(json.loads((Path(tmp) / "report.json").read_text())["matched"], 0)

    def test_isolate_replay_preserves_global_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            argv = ["batched", "--count", "3", "--case", "2", "--out", tmp]
            with (patch("sys.argv", argv), patch.object(batched, "_toolchain"),
                  patch.object(batched, "check", return_value="2 8\n"),
                  redirect_stdout(io.StringIO())):
                batched.main()
            report = json.loads((Path(tmp) / "report.json").read_text())
            self.assertEqual(report["batches"][0]["start"], 2)
            self.assertEqual(report["matched"], 1)
