"""Exercise the explicit-model adapter, with real checkers when provisioned."""
import importlib.util
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

from bridge import Model, ModelError, Snapshot, _parse, _stage
from bridge.channel import SOURCE, properties
from rattlec.lower import lower


class Bridge(unittest.TestCase):
    def test_model_contracts_survive_staging(self):
        with tempfile.TemporaryDirectory() as folder:
            crate = lower(_stage(SOURCE, Path(folder)), strict=True)
            self.assertEqual(set(crate.units), {Path("main.rs"), Path("model.rs")})
            checks = [n["kind"] for n in crate.notes if n["status"] == "runtime"]
            self.assertEqual(checks, ["requires", "ensures"])

    def test_distinguish_terminal_and_failure(self):
        self.assertEqual(_parse(b"row\n", False), [])
        for invalid in [b"", b"row", b"debug\n", b"row\t|0|\n", b"row\ta|z|true\n"]:
            with self.assertRaises(ModelError):
                _parse(invalid, False)

    def test_multiple_snapshots_and_ordered_edges(self):
        self.assertEqual(_parse(b"row\t|5,2|safe\t|-1,4|\n", True),
                         [("", Snapshot((5, 2), frozenset({"safe"}))),
                          ("", Snapshot((-1, 4), frozenset()))])
        self.assertEqual(_parse(b"row\tlose|0|a,b\tsend|1|b\n", False),
                         [("lose", Snapshot((0,), frozenset({"a", "b"}))),
                          ("send", Snapshot((1,), frozenset({"b"})))])

    @unittest.skipUnless(importlib.util.find_spec("stateright"), "needs stateright-frontends/python")
    def test_real_client_query_batch(self):
        import stateright as sr

        self.assertEqual(sr.VERSION, "stateright/1")
        nodes, _, queries = sr._plan(properties())
        self.assertEqual(len(queries), 13)
        weak, strong = queries[4]["fair"][0], queries[5]["fair"][0]
        self.assertEqual(weak["id"], strong["id"])
        self.assertEqual(nodes[weak["id"]]["op"], "step")
        self.assertFalse(weak["strong"])
        self.assertTrue(strong["strong"])


class LiveBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not (importlib.util.find_spec("stateright") and shutil.which("stateright-engine")):
            message = "needs stateright-frontends/python and stateright-engine"
            if os.environ.get("RATTLEC_REQUIRE_BRIDGE") == "1":
                raise RuntimeError(message)
            raise unittest.SkipTest(message)

    def test_live_replay_and_bound(self):
        with Model(SOURCE, params=[4], strict=True) as model:
            batch = properties()
            report = model.check(*batch, timeout=20)
            self.assertEqual(report.complete.states, 9)
            self.assertEqual(report.complete.edges, 13)
            by_name = {r.name: r for r in report.results}
            self.assertEqual(by_name["weak"].verdict, "Violated")
            self.assertEqual(by_name["strong"].verdict, "Verified")
            trace = by_name["weak"].trace
            self.assertTrue(trace.cycle)
            self.assertIn("loss", {h.action for h in trace.cycle})
            model.replay(trace, report.mode)
            cutoff = model.check(*batch, limits={"states": 8}, timeout=20)
            self.assertIsNone(cutoff.complete)
            self.assertTrue(all(r.verdict == "Inconclusive" for r in cutoff.results))

    def test_contract_failure_aborts_expansion(self):
        with tempfile.TemporaryDirectory() as folder:
            faulty = Path(folder) / "broken.rt"
            faulty.write_text(SOURCE.read_text().replace("i < n }", "i > n }"))
            with Model(faulty, params=[1], strict=True) as model:
                with self.assertRaisesRegex(ModelError, "worker failed"):
                    model.check(*properties(), timeout=20)

    def test_upstream_conformance(self):
        import stateright as sr

        path = Path(sr.__file__).resolve().parents[2] / "tests/conformance.py"
        if not path.exists():
            if os.environ.get("RATTLEC_REQUIRE_BRIDGE") == "1":
                self.fail("set PYTHONPATH to the checkout's python directory")
            self.skipTest("requires upstream conformance tests in source checkout")
        validate = runpy.run_path(str(path))["validate"]
        backends = ["stateright-tl"]
        if shutil.which("stateright-upstream"):
            backends.append("stateright")
        for backend in backends:
            for mode in ("Terminal", "Tlc"):
                for n, limit in [(1, 0), (4, 9), (4, 8)]:
                    with self.subTest(backend=backend, mode=mode, n=n, limit=limit):
                        command = [sys.executable, "-m", "bridge.channel", backend, mode,
                                   str(n), str(limit)]
                        run = subprocess.run(command, text=True, capture_output=True, timeout=45)
                        self.assertEqual(run.returncode, 0, run.stderr)
                        validate(run.stdout, backend, mode, n, limit)


if __name__ == "__main__":
    unittest.main()
