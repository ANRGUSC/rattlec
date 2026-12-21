from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from tools.inventory import compare_frozen, groups, inventory, invoke
from tools.inventory import classify, clean_overlap, outcome, repeated_observations, summary, threshold_failures


class InventoryTests(unittest.TestCase):
    def test_layout(self):
        self.assertEqual(classify("tests/programs/a/b/src/main.rt"), "entry")
        self.assertEqual(classify("examples/main.rs"), "entry")
        self.assertEqual(classify("tests/errors/sub/main.rt"), "negative")
        self.assertEqual(classify("library/core/tests/keyed/lib.rt"), "other")
        self.assertEqual(classify("tests/contracts.antt"), "other")
        self.assertIsNone(classify("library/core/src/lib.rt"))
        self.assertIsNone(classify("tests/errors/x.stderr"))

    def test_runtime(self):
        run = dict(exit=42, has_stderr=False, stdout="x")
        good = dict(exit=0, run=run)
        def status(other):
            return outcome(dict(official=good, preview=other))
        self.assertEqual(status(good), "match")
        self.assertEqual(status(dict(exit=0, run=dict(run, stdout="y"))), "difference")
        self.assertEqual(status(dict(exit=1, stderr="error")), "preview_rejection")
        self.assertEqual(status(dict(exit=0, run=dict(timeout=True))), "preview_run_timeout")
        self.assertEqual(status(dict(exit=0, run=dict(run, exit=-9))), "preview_signal_or_stderr")
        self.assertEqual(status(dict(exit=0)), "preview_error")

    def test_denominator(self):
        rows = [dict(kind="entry", status=s) for s in
                ["match", "preview_rejection", "official_rejection", "official_run_timeout"]]
        result = summary(rows + [dict(kind="negative")])
        self.assertEqual(result["all_entries_pct"], 25)
        self.assertEqual(result["match_pct"], 50)
        self.assertIsNone(summary([dict(kind="entry")])["match_pct"])

    def test_git_inventory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            def git(*args):
                return subprocess.check_output(["git", "-C", root, *args]).decode().strip()
            git("init", "-q")
            for name in ["tests/programs/src/main.rt", "examples/main.rs", "library/x/src/lib.rt"]:
                p = root / name
                p.parent.mkdir(parents=True)
                p.write_text("fn main() {}")
            alias = root / "examples/helper.rt"
            alias.symlink_to("../tests/programs/src/main.rt")
            git("add", ".")
            git("-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-qm", "pin")
            (root / "examples/main.rt").write_text("untracked")
            with self.assertRaises(ValueError):
                inventory(root)
            with patch("tools.inventory.PIN", git("rev-parse", "HEAD")):
                rows = inventory(root)
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0]["target"], "tests/programs/src/main.rt")
            alias.unlink()
            alias.symlink_to("../../external.rt")
            with patch("tools.inventory.PIN", git("rev-parse", "HEAD")):
                with self.assertRaises(ValueError):
                    inventory(root)
            self.assertEqual(groups(rows)["tests/programs"]["entries"], 1)

    def test_invoke(self):
        def run(body, timeout=5):
            return invoke([sys.executable, "-c", body], Path.cwd(), timeout)
        output = run("import sys; print('x'*8192,file=sys.stderr)")
        self.assertEqual(len(output["stderr"]), 400)
        self.assertTrue(output["has_stderr"])
        self.assertEqual(run("import time; time.sleep(10)", 0.05), {"timeout": True})

    def test_frozen_denominator(self):
        with tempfile.TemporaryDirectory() as directory:
            baseline = Path(directory) / "before.tsv"
            baseline.write_text("path\tstatus\na\tmatch\nb\tpreview_rejection\nc\tofficial_rejection\n")
            rows = [dict(kind="entry", path=path, status="match") for path in ("b", "c", "d")]
            self.assertEqual(compare_frozen(rows, baseline),
                             dict(eligible=2, matching=1, match_pct=50, lost=["a"],
                                  gained=["b"], missing=["a"], added=["d"]))

    def test_rejection_triage_keeps_observation(self):
        body = ("import sys; print('rattlec: proof-only notes' * 120, file=sys.stderr); "
                "print('error[E0425]: unresolved symbol', file=sys.stderr); sys.exit(1)")
        cmd = [sys.executable, "-c", body]
        plain = invoke(cmd, Path.cwd(), 5)
        with_diagnostic = invoke(cmd, Path.cwd(), 5, compile_step=True)
        self.assertEqual(with_diagnostic.pop("category"), "E0425")
        self.assertEqual(with_diagnostic.pop("diagnostic"), "error[E0425]: unresolved symbol")
        self.assertEqual(plain, with_diagnostic)
        self.assertNotIn("E0425", plain["stderr"])

    def test_overlap_never_changes_the_original_match(self):
        a = dict(exit=0, stdout="a", stderr="", has_stderr=False)
        b = dict(a, stdout="b")
        official = dict(exit=0, run=a)
        preview = dict(exit=0, run=b)
        self.assertEqual(outcome(dict(official=official, preview=preview)), "difference")
        self.assertTrue(clean_overlap([a, b], [b]))
        self.assertFalse(clean_overlap([a], [dict(a, has_stderr=True), dict(a, exit=-9), dict(timeout=True)]))
        self.assertFalse(clean_overlap([a], [b]))
        self.assertEqual(repeated_observations([dict(path="x", preview_overlap=True),
                                                dict(path="y", preview_overlap=False)], "preview"),
                         dict(repeated_disagreements=2, observed_overlap=["x"], no_observed_overlap=["y"]))
        self.assertEqual(outcome(dict(official=official, preview=preview,
                                      compatibility=official), preview="compatibility"), "match")


    def test_independent_threshold_gates(self):
        report = {"frozen": {"eligible": 463, "matching": 400},
                  "compatibility_frozen": {"eligible": 463, "matching": 440}}
        self.assertEqual(threshold_failures(report, 400, 440), [])
        self.assertEqual(threshold_failures(report, 440, 440),
                         ["frozen: 400/463 matches; required 440"])
        self.assertEqual(threshold_failures(report, compatibility=441),
                         ["compatibility_frozen: 440/463 matches; required 441"])
        self.assertTrue(threshold_failures({"frozen": {"eligible": 462, "matching": 440}}, 440))
        self.assertTrue(threshold_failures({}, 440))
