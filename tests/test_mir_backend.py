import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from rattlec.mir import hybrid, compile_mir
from tools.mir_inventory import frozen


class MirBackend(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "main.rt"
        self.source.write_text("fn main() {}")
        self.work = self.root / "work"
        self.calls = []

    def backend(self, cmd, **options):
        self.calls.append(cmd[1])
        output = Path(cmd[5])
        if cmd[1] == "object":
            self.assertEqual(Path(cmd[6]).read_bytes(), b"bodies")
        if cmd[1] == "link":
            self.assertIn("--unproved", cmd)
            self.assertEqual(Path(cmd[-1]).read_bytes(), b"object")
        output.write_bytes(cmd[1].encode())
        return SimpleNamespace(returncode=0)

    def native(self, status, code):
        def invoke(cmd, *args, **kwargs):
            directory = self.work / "output"
            directory.mkdir()
            (directory / "compatibility.json").write_text(json.dumps({"status": status}))
            if code == 0:
                (self.work / "native").write_bytes(b"native")
            return {"exit": code}
        return invoke

    def test_rejection_compiles_serialized_bodies(self):
        with patch("rattlec.mir.subprocess.run", self.backend):
            exe, report = hybrid(self.root, "compiler", self.source, self.work, self.native("rejected", 1))
        self.assertEqual(self.calls, ["bodies", "object", "link"])
        self.assertEqual(exe.read_bytes(), b"link")
        self.assertFalse(report["verified"])
        self.assertFalse(report["mir"]["guards"])
        self.assertEqual(report["backend"], "mir")

    def test_success_and_driver_failure_do_not_trigger_mir(self):
        for status, code in (("built", 0), ("error", 1), ("unavailable", 2)):
            self.work = self.root / status
            with patch("rattlec.mir.subprocess.run", self.backend):
                _, report = hybrid(self.root, "compiler", self.source, self.work, self.native(status, code))
            self.assertEqual(report["preview"]["exit"], code)
            self.assertEqual(self.calls, [])

    def test_missing_intermediate_fails_closed(self):
        with patch("rattlec.mir.subprocess.run", return_value=SimpleNamespace(returncode=0)):
            with self.assertRaises(ValueError):
                compile_mir(self.root, "compiler", self.source, self.work)
        self.assertFalse((self.work / "program").exists())
        with self.assertRaises(FileExistsError):
            compile_mir(self.root, "compiler", self.source, self.work)

    def test_frozen(self):
        self.assertEqual(len(set(frozen())), 463)
