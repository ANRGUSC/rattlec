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

    def test_completion_may_begin_in_prefix(self):
        from rattlec.replay import terminal_indices
        hops = [dict(self.graph["edges"][i], edge=i) for i in self.indices]
        end = hops[-1]["to"]
        stop = {"from": end, "to": end, "edge": None, "action": "stutter"}
        for prefix in (hops, hops + [stop, stop]):
            self.assertEqual(terminal_indices(self.graph, dict(prefix=prefix, cycle=[stop])), self.indices)
        for bad in (dict(prefix=[], cycle=[dict(stop, **{"from": 0, "to": 0})]),
                    dict(prefix=hops, cycle=[dict(stop, to=0)]),
                    dict(prefix=hops[:-1], cycle=hops[-1:]),
                    dict(prefix=hops, cycle=[])):
            with self.assertRaises(ValueError):
                terminal_indices(self.graph, bad)

    @unittest.skipUnless(shutil.which("rustc"), "requires rustc")
    def test_graph_regeneration_detects_false_contract(self):
        from rattlec.replay import validate_graph
        from rattlec.state_contracts import annotate
        artifact = Path(os.environ["RATTLEC_MIR_SAMPLES"]) / "split_pair" / "crate.rtb"
        report = analyze(artifact)
        self.graph.update(backend="upstream-mir", compiler=report["compiler"],
                          artifact_sha256=report["artifact_sha256"])
        annotate(self.graph, [], ["X == 3"])
        validate_graph(self.graph, artifact)
        self.graph["states"][0]["props"].remove("contracts_ok")
        with self.assertRaisesRegex(ValueError, "graph differs"):
            validate_graph(self.graph, artifact)

    def test_cutoff_is_not_terminal(self):
        from tools.native_matrix import bounded
        self.graph["edges"].pop(0)
        with self.assertRaisesRegex(ValueError, "missing schedule"):
            bounded(self.graph)
