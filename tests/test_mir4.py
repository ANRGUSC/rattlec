"""Checksummed wire tests plus a live pinned-compiler suite for CI."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from rattlec.mir_analysis import analyze, graph, main
from rattlec.mir_codec import COMPILER, MirError, Reader, checksum, decode


def checked(payload):
    return payload + checksum(payload).to_bytes(8, "little")


def counted(data):
    return len(data).to_bytes(4, "little") + data


def fixture(statement):
    """One minimal function plus an empty summary. No compiler needed."""
    versions = checked(b"\x00\x00")
    header = f"rattle {COMPILER} bodies\n".encode()
    header += len(versions).to_bytes(8, "little") + versions + checked(bytes(4))
    # Generics, parameters, unit result, variables, entry, one statement.
    fn = counted(bytes(6) + b"\x02" + counted(statement))
    defined = bytes(8) + b"\x01f\x00\x01" + fn + bytes(8) + counted(bytes(7))
    return header + checked(b"\x01" + defined + bytes(4)) + checked(bytes(4)) * 2


def node(offset, kind, *args):
    return dict(offset=offset, kind=kind, args=list(args))


def cfg(*body):
    return graph(dict(entry=dict(kind="Start"), body=body, has_body=True))["nodes"]


class Wire(unittest.TestCase):
    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            src, dst = (Path(directory) / name for name in ("input.rtb", "output.json"))
            src.write_bytes(fixture(b"\x10"))  # Unreachable
            main([str(src), "-o", str(dst)])
            result = json.loads(dst.read_text())
            self.assertFalse(result["verified"])
            fn, = result["functions"]
            self.assertEqual(fn["entry"], 0)
            self.assertEqual(fn["nodes"][0]["kind"], "Unreachable")
            self.assertEqual(src.read_bytes()[fn["nodes"][0]["offset"]], 16)

    def test_integrity(self):
        data = fixture(b"\x10")
        for size in range(len(data)):
            with self.subTest(size=size), self.assertRaises(MirError):
                decode(data[:size])
        for offset in (0, 8, 40, 60, 90, -1):
            changed = bytearray(data)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(MirError):
                decode(bytes(changed))
        with self.assertRaisesRegex(MirError, "unknown Statement tag"):
            decode(fixture(b"\xff"))
        with self.assertRaisesRegex(MirError, "trailing bytes"):
            decode(fixture(b"\x10\x00"))
        with self.assertRaisesRegex(MirError, "invalid Exit"):
            graph(decode(fixture(b"\x0c\x00"))["functions"][0])

    def test_integers(self):
        self.assertEqual(Reader(b"\xff\xff\x00\x00\x00").packed("u32"), 255)
        self.assertEqual(Reader(b"\x02" + bytes([255]) * 16).packed("u128"), 2**128 - 1)
        self.assertEqual(Reader(b"\x01" + bytes(8)).packed("i64"), -1)
        with self.assertRaises(MirError):
            Reader(b"\xff" + bytes(4)).packed("u32")

    def test_nested_exits(self):
        branch = node(4, "Cond", {}, [node(5, "Exit", 0)], [node(6, "Exit", 1)])
        storage = node(3, "WithStorage", 0, {}, [branch])
        nodes = cfg(node(1, "Block", [node(2, "Loop", [storage])]), node(7, "Return", {}))
        self.assertEqual([n["successors"] for n in nodes], [[1], [2], [3], [4, 5], [1], [6], []])

    def test_switch_keys_and_fallthrough(self):
        arms = [dict(keys=[3, 4], body=[]), dict(keys=[6], body=[node(2, "Abort", {})])]
        switch, abort, fault = cfg(node(1, "Switch", {}, arms, []))
        self.assertEqual(switch["args"][1], [[3, 4], [6]])
        self.assertEqual(switch["successors"], [2, 1, 2])
        self.assertEqual(abort["successors"], [])
        self.assertEqual(fault["kind"], "MissingReturn")

    def test_resume(self):
        fn = graph(dict(entry=dict(kind="Resume", args=[{}, 1, 2]), has_body=True,
                        body=[node(2, "Label", 1), node(3, "Return", {})]))
        self.assertEqual(fn["nodes"][fn["entry"]]["successors"], [1])
        self.assertEqual(fn["nodes"][0]["labels"], [1])


@unittest.skipUnless(os.getenv("RATTLEC_MIR_SAMPLES"), "set RATTLEC_MIR_SAMPLES to emitted crates")
class Upstream(unittest.TestCase):
    def test_increment(self):
        report = analyze(Path(os.environ["RATTLEC_MIR_SAMPLES"]) / "increment/crate.rtb")
        functions = {fn["name"]: fn for fn in report["functions"]}
        inc = functions["rattle_preview::increment"]
        self.assertEqual(inc["parameters"], [inc["result"]])
        self.assertEqual(inc["result"]["args"][0]["kind"], "U8")
        self.assertEqual([n["kind"] for n in inc["nodes"]], ["Assign", "Return"])
        self.assertEqual(inc["nodes"][0]["args"][1]["args"][0]["kind"], "Add")
        self.assertIn(inc["id"], [n["callee"] for n in functions["rattle_preview::main"]["nodes"]])

    def test_crates(self):
        directory = Path(os.environ["RATTLEC_MIR_SAMPLES"])
        samples = sorted(directory.glob("*/crate.rtb"))
        self.assertGreaterEqual(len(samples), 26)
        for path in samples:
            with self.subTest(crate=path.parent.name):
                report = analyze(path)
                self.assertEqual(report, json.loads(json.dumps(report)))
                for function in report["functions"]:
                    nodes = function["nodes"]
                    for index, statement in enumerate(nodes):
                        self.assertEqual(statement["id"], index)
                        self.assertTrue(all(0 <= t < len(nodes) for t in statement["successors"]))
        lock = analyze(directory / "lock_churn/crate.rtb")
        worker, = [f for f in lock["functions"] if f["name"] == "rattle_preview::lock"]
        loop, = [n for n in worker["nodes"] if n["kind"] == "Loop"]
        self.assertTrue(any(loop["id"] in n["successors"] and n["id"] > loop["id"]
                            for n in worker["nodes"]))
