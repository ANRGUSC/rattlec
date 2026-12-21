from pathlib import Path
import unittest

from rattlec.extract import explore
from rattlec.atomic_ir import lower


def graph(name, names, **kwargs):
    return explore(lower(Path(f"examples/{name}.rt").read_text()), names=names, **kwargs)


class Extraction(unittest.TestCase):
    def test_lock(self):
        g = graph("starvation", ["L", "W"])
        self.assertTrue(g["complete"])
        self.assertIn("req_W", g["states"][0]["props"])
        self.assertEqual(len([e for e in g["edges"] if e["from"] == 0]), 2)
        self.assertTrue(any(e["action"] == "retry_W" for e in g["edges"]))
        for e in g["edges"]:
            self.assertEqual("grant_W" in g["states"][e["to"]]["props"], e["action"] == "acquire_W")

    def test_interference(self):
        g = graph("livelock", ["A", "B"])
        self.assertTrue(any(e["action"] == "retry_A" for e in g["edges"]))
        self.assertTrue(any("done_A" in s["props"] for s in g["states"]))
        finite = graph("bounded", ["A", "B"])
        self.assertTrue(any("done_B" in s["props"] for s in finite["states"]))
        self.assertFalse(any("done_B" in s["props"] for s in g["states"]))

    def test_truncation(self):
        g = graph("livelock", ["A","B"], limit=2)
        self.assertFalse(g["complete"])
        self.assertEqual(len(g["states"]), 2)
        with self.assertRaises(ValueError):
            graph("livelock", ["B","B"])
