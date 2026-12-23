import os
from pathlib import Path
import shutil
import unittest

from rattlec.extract import explore
from rattlec.graph_mir import lower_mir
from rattlec.mir_analysis import analyze
from rattlec.replay import schedule, replay


@unittest.skipUnless(os.getenv("RATTLEC_MIR_SAMPLES"), "requires real Rattle MIR")
class NativeReplay(unittest.TestCase):
    def setUp(self):
        path = Path(os.environ["RATTLEC_MIR_SAMPLES"]) / "split_pair"
        self.source = (path / "source.rt").read_text()
        self.graph = explore(lower_mir(analyze(path / "crate.rtb")))
        self.graph["harness"] = "main::join"
        self.indices = []
        state = 0
        for worker in ("split", "pair", "pair", "split"):
            index, edge = next((i, e) for i, e in enumerate(self.graph["edges"])
                               if e["from"] == state and e["thread"] == worker)
            self.indices.append(index)
            state = edge["to"]

    def test_terminal_only(self):
        self.assertEqual(schedule(self.graph, self.indices)[2][-1], "0 store X [1, 0]")
        for invalid in (self.indices[:-1], self.indices[1:], [-1], [False]):
            with self.assertRaises(ValueError):
                schedule(self.graph, invalid)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_native_and_fault(self):
        replay(self.source, self.graph, self.indices)
        with self.assertRaisesRegex(ValueError, "native events differ"):
            replay(self.source.replace("old + 1", "old + 2"), self.graph, self.indices)
