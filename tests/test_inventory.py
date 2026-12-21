import unittest
from tools.inventory import classify, outcome, summary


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
