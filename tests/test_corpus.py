"""Offline checks of the frozen upstream sample and its expected behaviors."""
import os
import shutil
import unittest
import tempfile
from pathlib import Path

from fixtures.compatibility import Case, cases, run_case
from rattlec.lower import lower
from rattlec.lexer import matching, tokenize


class Corpus(unittest.TestCase):
    def test_inventory_and_lowering(self):
        suite = list(cases())
        self.assertEqual(len(suite), 37)
        self.assertEqual(sum(bool(case.panic) for case in suite), 6)
        for case in suite:
            with self.subTest(name=case.name), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / case.name
                source.write_text(case.source)
                lowered = lower(source).units[Path("main.rs")]
                matching(tokenize(lowered))
                self.assertIn("fn main(", lowered)
                self.assertNotIn("#![dialect(Rust)]", lowered)
                if case.group == "diverse":
                    self.assertEqual(lowered.count("pub fn app_"), 100)
                if case.name in ("never.rt", "triples.rt", "frugal.rt", "forks.rt", "macros.rt"):
                    self.assertIn("rattlec: ensures failed", lowered)

    @unittest.skipUnless(shutil.which(os.environ.get("RUSTC", "rustc")), "requires rustc")
    def test_native(self):
        for case in cases():
            with self.subTest(name=case.name):
                status, diagnostic = run_case(case)
                self.assertEqual(status, "pass", diagnostic)

    @unittest.skipUnless(shutil.which(os.environ.get("RUSTC", "rustc")), "requires rustc")
    def test_bad_contracts(self):
        good = """fn inc(n: u8) -> u8
    requires { n < 10 }
    ensures { result ≡ n + 1 }
{ if n == 0 { return 1; } n + 1 }
fn main() -> u8 { inc(0) }
"""
        for name, source, msg in [
            ("good", good, ""), ("pre", good.replace("inc(0)", "inc(10)"), "requires failed"),
            ("post", good.replace("return 1", "return 2"), "ensures failed"),
        ]:
            with self.subTest(name=name):
                case = Case("guards", name + ".rt", source, exit_code=1, panic=msg)
                status, diagnostic = run_case(case)
                self.assertEqual(status, "pass", diagnostic)
