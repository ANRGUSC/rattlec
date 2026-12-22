"""Exercise compiler-produced MIR, without invoking source lowering."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rattlec.extract import explore, main
from rattlec.graph_mir import lower_mir
from rattlec.mir_analysis import analyze
from tools.check_graphs import PAIRS, compare


@unittest.skipUnless(os.getenv("RATTLEC_MIR_SAMPLES"), "set RATTLEC_MIR_SAMPLES to emitted crates")
class MirGraphs(unittest.TestCase):
    def path(self, name):
        return Path(os.environ["RATTLEC_MIR_SAMPLES"]) / name / "crate.rtb"

    def test_full_matrix(self):
        self.assertEqual(len(PAIRS), 25)
        for pair in PAIRS:
            path = self.path("_".join(pair))
            artifact = path.read_bytes()
            model = lower_mir(analyze(path))
            for modulus in (2, 4, 8):
                with self.subTest(pair=pair, modulus=modulus):
                    graph = explore(model, modulus=modulus)
                    compare(pair, modulus, graph)
                    for edge in graph["edges"]:
                        self.assertEqual(artifact[edge["offset"]], 4)  # Statement::Call

    @patch("rattlec.extract.lower", side_effect=AssertionError("source fallback"))
    @patch("rattlec.extract.compile_preview", side_effect=AssertionError("native fallback"))
    def test_cli_and_cutoff(self, *_):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "graph.json"
            for name, states, edges in (("starvation", 36, 60), ("livelock", 72, 128)):
                path = self.path(name)
                args = [str(path), "--names", "A", "B", "-o", str(out)]
                self.assertEqual(main(args), 0)
                graph = json.loads(out.read_text())
                self.assertEqual(graph["threads"], ["A", "B"])
                self.assertEqual(graph["artifact_sha256"], analyze(path)["artifact_sha256"])
                self.assertEqual(graph["harness"], "main::join")
                self.assertEqual((len(graph["states"]), len(graph["edges"])), (states, edges))
                self.assertEqual(main([*args, "--limit", "2"]), 2)
                self.assertFalse(json.loads(out.read_text())["complete"])

    def test_custom_harness(self):
        analysis = analyze(self.path("atomic_steps"))
        with self.assertRaisesRegex(ValueError, "join"):
            lower_mir(analysis)
        # split contains a Rust-dialect overflow panic and diagnostic data.
        with self.assertRaisesRegex(ValueError, "unsupported"):
            lower_mir(analysis, ["bump", "split"])
        graph = explore(lower_mir(analysis, ["bump"] * 3))
        self.assertEqual((len(graph["states"]), len(graph["edges"])), (8, 12))
        self.assertEqual(len(set(graph["threads"])), 3)
        self.assertTrue(graph["states"][-1]["label"].startswith("X=3 |"))

    def test_cfg_drives_extraction(self):
        analysis = analyze(self.path("ticket_reset"))
        ticket = next(f for f in analysis["functions"] if f["name"].endswith("::ticket"))
        call = next(n for n in ticket["nodes"] if n["kind"] == "Call")
        arg = call["args"][2][1]
        arg["args"][1] = 2
        with self.assertRaisesRegex(AssertionError, "shared words"):
            compare(("ticket", "reset"), 4, explore(lower_mir(analysis)))
        call["args"][1]["args"][0] = "unknown"
        with self.assertRaisesRegex(ValueError, "unsupported MIR call"):
            lower_mir(analysis)

    def test_rejects_ordering_and_dead_join(self):
        analysis = analyze(self.path("lock_reset"))
        lock = next(f for f in analysis["functions"] if f["name"].endswith("::lock"))
        order = next(n for n in lock["nodes"] if n["kind"] == "Assign"
                     and n["args"][1]["kind"] == "Construct")
        order["args"][1]["args"][1] = 0
        with self.assertRaisesRegex(ValueError, "SeqCst"):
            lower_mir(analysis)
        entry = next(f for f in analysis["functions"] if f["name"].endswith("::main"))
        entry["nodes"][0]["successors"] = [entry["nodes"][-1]["id"]]
        with self.assertRaisesRegex(ValueError, "straight-line"):
            lower_mir(analysis)
