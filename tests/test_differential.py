"""Small fixtures exercise the harness itself independently of either toolchain."""
from argparse import Namespace
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.corpus import Case, builtins, generated, stage, strip_contracts, upstream
from tools.differential import compare, invoke, main, minimize


class Differential(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.args = Namespace(timeout=2, run_timeout=1, repeats=3, fast_only=False,
                              rattle_root=self.work, minimize=8)

    def test_strip_without_changing_literals_or_line_numbers(self):
        src = ('fn f() -> u8 requires { term { more } }\n'
               ' ensures key { result ≡ 3 }\n'
               ' { let x = "ensures { }"; /* requires { } */ 3 }')
        text = strip_contracts(src)
        self.assertEqual(len(text), len(src))
        self.assertEqual(text.splitlines()[-1], src.splitlines()[-1])
        self.assertNotIn("term", text)
        self.assertNotIn("key", text)
        self.assertNotIn("result", text)

    def test_discover_and_stage_upstream(self):
        crate = self.work / "tests/programs/counter"
        (crate / "src").mkdir(parents=True)
        (crate / "proofs").mkdir()
        (crate / "src/main.rt").write_text("mod child; fn main() {}")
        (crate / "src/child.rt").write_text("fn f() requires { x } {}")
        (crate / "proofs/pass.antt").write_text("ignored")
        self.assertEqual(len(list(upstream(self.work, "S5"))), 1)
        case, = upstream(self.work, "S2")
        path = stage(case, self.work / "staged")
        self.assertNotIn("requires", (path.parent / "child.rt").read_text())
        self.assertIn("requires", (crate / "src/child.rt").read_text())
        self.assertFalse((path.parent.parent / "proofs").exists())

    def test_seeded_generation(self):
        cases = list(generated(33, 12))
        self.assertEqual(cases, list(generated(33, 12)))
        self.assertNotEqual(cases, list(generated(34, 12)))
        self.assertTrue(all(0 <= c.expected_exit <= 88 for c in cases))
        self.assertTrue(any("thread::join" in c.source for c in cases))
        self.assertTrue(any("'a" in c.source for c in cases))

    def test_timeout_and_observations(self):
        run = lambda s: invoke([sys.executable, "-c", s], self.work, "run", 1)
        first, second = run("print(9)"), run("print(8)")
        self.assertNotEqual(first[1], second[1])
        self.assertEqual(run("raise SystemExit(12)")[0], 12)
        self.assertEqual(run("import sys; print('panic',file=sys.stderr)")[2], "panic")
        self.assertIsNone(invoke([sys.executable, "-c", "import time;time.sleep(5)"],
                                 self.work, "hang", .05))

    @patch("rattlec.proof.run_proof")
    @patch("tools.differential.invoke")
    def test_compiler_errors_never_count_as_rejection(self, call, proof):
        bad = next(builtins("S4", 1, 1))
        call.return_value = (2, "", "other")
        self.assertEqual(compare(bad, self.work, self.args)["status"], "error")
        proof.assert_not_called()
        call.return_value = (1, "", "other")
        proof.return_value = dict(status="failed", failure_kind="unknown")
        self.assertEqual(compare(bad, self.work / "trial", self.args)["status"], "error")
        proof.return_value = dict(status="failed", failure_kind="diagnostic")
        self.assertEqual(compare(bad, self.work / "trial2", self.args)["status"], "pass")
        call.return_value = (0, "", "empty")
        self.assertEqual(compare(bad, self.work / "trial3", self.args)["status"], "mismatch")

    @patch("rattlec.proof.run_proof")
    @patch("tools.differential.invoke")
    def test_upstream_uses_original_bazel_target(self, call, proof):
        src = self.work / "tests/first_programs/bank/src/main.rt"
        src.parent.mkdir(parents=True)
        src.write_text("fn main() {}")
        proof.return_value = dict(status="proved", binary="/fake")
        call.return_value = (0, "digest", "empty")
        folder = self.work / "out"
        folder.mkdir()
        result = compare(next(upstream(self.work, "S1")), folder, self.args)
        self.assertEqual(result["status"], "pass")
        self.assertTrue(proof.call_args.kwargs["upstream_target"])
        self.assertEqual(proof.call_args.args[0], src)

    @patch("rattlec.proof.run_proof")
    @patch("tools.differential.invoke")
    def test_negative_fragment_is_a_baseline(self, call, proof):
        src = self.work / "tests/errors/bad.rt"
        src.parent.mkdir(parents=True)
        src.write_text("let ;")
        src.with_suffix(".stderr").write_text("syntax error")
        case, = upstream(self.work, "S4")
        call.return_value = (1, "digest", "other")
        self.assertEqual(compare(case, self.work, self.args)["status"], "baseline")
        proof.assert_not_called()
        (self.work / "build.stderr").write_text("No module named rattlec.__main__")
        self.assertEqual(compare(case, self.work, self.args)["status"], "error")

    @patch("rattlec.proof.run_proof")
    @patch("tools.differential.invoke")
    def test_unproved_rejection_requires_review(self, call, proof):
        call.return_value = (1, "", "other")
        proof.return_value = dict(status="unproved", binary="/fake")
        row = compare(next(builtins("S2", 0, 1)), self.work, self.args)
        self.assertEqual(row["status"], "review")
        self.assertTrue(proof.call_args.kwargs["unproved"])

    @patch("rattlec.proof.run_proof")
    @patch("tools.differential.invoke")
    def test_repeated_outcomes_are_sets(self, call, proof):
        proof.return_value = dict(status="proved", binary="/fake")
        a, b = (0, "a", "empty"), (0, "b", "empty")
        case = Case("S5", "interleavings", "fn main() {}")
        for index, (last, expected) in enumerate([(a, "mismatch"), (b, "pass")]):
            call.side_effect = [a, a, a, b, a, a, last]
            row = compare(case, self.work / str(index), self.args)
            self.assertEqual(row["status"], expected)

    @patch("tools.differential.compare")
    def test_minimize_preserves_failure(self, trial):
        original = dict(status="mismatch", reason="observable")
        trial.side_effect = lambda case, *args: original if "fault" in case.source else dict(status="pass")
        minimize(Case("S6", "reduce", "fn main() {\nnoise\nfault (2 + (5 | 1))\n}\n"), original, self.args, self.work)
        reduced = (self.work / "minimized.rt").read_text()
        self.assertIn("fault 7", reduced)
        self.assertNotIn("noise", reduced)

    @patch("builtins.print")
    @patch("tools.differential.invoke", return_value=(1, "", "other"))
    def test_smoke_gates_unexpected_rejection(self, _, _print):
        args = ["--out", str(self.work), "--fast-only", "--suites", "S1", "S4"]
        self.assertEqual(main(args), 1)
        report = json.loads(next(self.work.glob("run-*/report.json")).read_text())
        self.assertIsNone(report["upstream"])
        self.assertEqual(report["suites"]["S4"]["counts"], {"smoke": 4})
        self.assertEqual(report["suites"]["S1"]["counts"], {"mismatch": 2})


if __name__ == "__main__":
    unittest.main()
