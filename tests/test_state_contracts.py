import shutil
import unittest
from rattlec.atomic_ir import lower
from rattlec.extract import explore
from rattlec.state_contracts import annotate
from tools.check_graphs import source


def graph(left, right="pair", limit=10000):
    return explore(lower(source((left, right)).read_text()), limit=limit)


class StateContracts(unittest.TestCase):
    def test_refuse_unknown_incomplete_and_vacuous(self):
        for model, inv, post in [
                (graph("ticket"), ["UNKNOWN == 0"], []),
                (graph("split", limit=2), ["true"], []),
                (graph("ticket", "churn"), [], ["X == 1"]),
                (graph("ticket"), ["X; panic!()"], [])]:
            with self.assertRaises(ValueError):
                annotate(model, inv, post)
            self.assertNotIn("contracts_ok", model["propositions"])

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_lost_updates_and_atomic_control(self):
        for left, failed in (("ticket", set()), ("split", {1, 2})):
            model = graph(left)
            annotate(model, ["X ≤ 3", "X + Y ≤ 6"], ["X ≡ 3"])
            self.assertEqual({s["shared"]["X"] for s in model["states"]
                              if "contracts_ok" not in s["props"]}, failed)
            self.assertTrue(all("invariant_1" in s["props"] for s in model["states"]))

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_arithmetic_failure_is_not_a_verdict(self):
        model = graph("split")
        with self.assertRaisesRegex(ValueError, "evaluation failed"):
            annotate(model, ["1 / X == 0"], [])
        self.assertNotIn("contracts", model)
