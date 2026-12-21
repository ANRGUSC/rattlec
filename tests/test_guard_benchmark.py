"""Frozen guard families, strict lowering and detection accounting."""
from collections import Counter
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rattlec import cli
from rattlec.lower import lower
from tools.guard_benchmark import corpus, measure


class GuardBenchmark(unittest.TestCase):
    def test_inventory(self):
        rows = list(corpus())
        self.assertEqual(len(rows), 400)
        digest = hashlib.sha256()
        for row in rows:
            payload = f"{row.name}\0{row.source}\0{row.exit_code}\0{row.panic}\0"
            digest.update(payload.encode())
        self.assertEqual(digest.hexdigest(),
                         "2536d0bd40c0dc42121d2fc45233d61660f3db4186564b207e46fa43575af5b5")
        self.assertEqual(len({row.name for row in rows}), 400)
        self.assertEqual(len({row.source for row in rows}), 400)
        self.assertEqual(Counter((row.group, bool(row.panic)) for row in rows),
                         {(kind, fault): 100 for kind in ("requires", "ensures")
                          for fault in (True, False)})
        for good, bad in zip(rows[::2], rows[1::2]):
            self.assertEqual(good.source.splitlines()[:2], bad.source.splitlines()[:2])
            self.assertFalse(good.panic)
            self.assertEqual(bad.panic, f"rattlec: {good.group} failed at line 2")

    def test_strict_lowering_of_all_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            for case in corpus():
                with self.subTest(case=case.name):
                    path = Path(tmp) / case.name
                    path.write_text(case.source)
                    unit = lower(path, strict=True).units[Path("main.rs")]
                    self.assertEqual(unit.count(f"rattlec: {case.group} failed at line 2"), 1)

    def test_rustc_intermediates_are_private_per_invocation(self):
        with tempfile.TemporaryDirectory() as tmp, patch("rattlec.cli.subprocess.run") as run:
            source = Path(tmp) / "example.rt"
            source.write_text(next(corpus()).source)
            run.return_value.returncode = 1  # inspect the invocation without needing rustc
            directories = []
            for variant in ("first", "second"):
                out = Path(tmp) / variant
                args = cli.parser().parse_args(["build", str(source), "--out-dir", str(out)])
                self.assertEqual(cli.preview(args, [], {}), 1)
                command = run.call_args.args[0]
                directory = Path(command[command.index("--out-dir") + 1])
                self.assertEqual(directory.parent, out)
                self.assertIn(f"--emit=link={directory}/artifact", command)
                directories.append(directory)
            self.assertNotEqual(*directories)

    def test_errors_never_count_as_detections(self):
        good, bad = list(corpus())[:2]
        for case, status, detail, expected in [
            (good, "pass", "", "clean"),
            (bad, "pass", "", "detected"),
            (bad, "expected_panic_missing", "exit 2\n", "missed"),
            (bad, "expected_panic_missing", "exit -6\n", "error"),
            (bad, "expected_panic_missing", "exit 101\nrattlec: ensures failed at line 2", "wrong_guard"),
            (bad, "expected_panic_missing", "exit 101\nindex out of bounds", "error"),
            (good, "unexpected_exit", "rattlec: requires failed at line 2", "false_alarm"),
            (good, "compile_failure", "rattlec: requires failed at line 2", "error"),
            (bad, "compile_timeout", "", "error"),
        ]:
            with self.subTest(status=status, detail=detail), patch(
                    "tools.guard_benchmark.run_case", return_value=(status, detail)):
                self.assertEqual(measure(case)["outcome"], expected)
