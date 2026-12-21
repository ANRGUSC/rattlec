"""Independent graph checks and a compile-only validation of the same sources."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rattlec.atomic_ir import lower
from rattlec.extract import explore
from tools.check_graphs import ROOT, PAIRS, check, compare, source


class GraphMatrix(unittest.TestCase):
    def test_frozen_matrix(self):
        self.assertEqual(len(PAIRS), 25)
        self.assertEqual({source(p) for p in PAIRS}, set(ROOT.glob("*.rt")))
        for pair in PAIRS:
            for modulus in (2, 4, 8):
                with self.subTest(pair=pair, modulus=modulus):
                    check(pair, modulus)

    def test_split_increment_can_lose_both_concurrent_updates(self):
        def terminal_counts(worker):
            pair = (worker, "pair")
            graph = explore(lower(source(pair).read_text()), modulus=4)
            return {int(node["label"].split(",")[0].split("=")[1])
                    for node in graph["states"]
                    if set(node["props"]) == {"done_" + worker, "done_pair"}}

        self.assertEqual(terminal_counts("split"), {1, 2, 3})
        self.assertEqual(terminal_counts("ticket"), {3})

    def test_rejects_bad_graphs(self):
        pair = ("ticket", "reset")
        for mutation in (
            lambda g: g.update(complete=False),
            lambda g: g["states"][0].update(label="X=7, Y=2"),
            lambda g: g["states"][1]["props"].append("done_ticket"),
            lambda g: g["edges"][0].update(to=0),
            lambda g: g["edges"][0].update(action="store_ticket"),
            lambda g: g["edges"].pop(),
            lambda g: g["edges"].append(g["edges"][0]),
        ):
            graph = explore(lower(source(pair).read_text()))
            mutation(graph)
            with self.assertRaises(AssertionError):
                compare(pair, 4, graph)

    def test_rejects_incorrect_lowering(self):
        pair = ("ticket", "copy")
        src = source(pair).read_text().replace("fetch_add(1,", "fetch_add(2,")
        with self.assertRaisesRegex(AssertionError, "shared words"):
            compare(pair, 4, explore(lower(src)))

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_preview_builds(self):
        with tempfile.TemporaryDirectory() as d:
            for pair in PAIRS:
                with self.subTest(pair=pair):
                    path = source(pair)
                    proc = subprocess.run(
                        [sys.executable, "-m", "rattlec", "build", str(path),
                         "--out-dir", str(Path(d) / path.stem)],
                        cwd=ROOT.parents[1], capture_output=True, text=True, timeout=90,
                    )
                    self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
