import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from rattlec.cli import main
from rattlec.lower import lower


class Driver(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.path = self.work / "main.rt"
        self.out = self.work / "out"
        self.path.write_text("fn main() -> u8 ensures { result ≡ 0 } { 0 }")

    def invoke(self, cmd, *flags):
        self.log = io.StringIO()
        with contextlib.redirect_stderr(self.log):
            return main([cmd, str(self.path), "--out-dir", str(self.out), *flags])

    def test_two_modules(self):
        self.path.write_text("mod calc; fn main() -> u8 { calc::add(1) }")
        (self.work / "calc.rt").write_text("pub fn add(x:u8) -> u8 requires { x < 255 } { x+1 }")
        (self.work / "proofs").mkdir()
        (self.work / "proofs" / "bad.rt").write_bytes(b'\xff')
        self.assertEqual(self.invoke("emit"), 0)
        self.assertIn("requires failed", (self.out / "src/calc.rs").read_text())
        self.assertFalse((self.out / "src/proofs").exists())
        (self.work / "calc.rs").touch()
        self.assertEqual(self.invoke("emit"), 1)

    def test_guard_policy(self):
        for bad in ("mod proofs;", "fn f(){unsafe {}}", "fn f(x:f32) {}",
                    "fn f(){ include!(\"other.rt\"); }", "fn __rattlec_test() {}"):
            self.path.write_text(bad)
            with self.subTest(bad=bad):
                self.assertEqual(self.invoke("emit"), 1)
        self.path.write_text("fn f() requires { specs.Magic } {}")
        self.assertEqual(self.invoke("emit", "--strict"), 1)
        self.assertEqual(self.invoke("emit"), 0)
        self.assertIn("proof-only", self.log.getvalue())

    def test_missing_tool(self):
        self.assertEqual(self.invoke("build", "--rustc", str(self.work / "missing")), 2)
        with patch.dict(os.environ, {"RATTLE_ROOT": "", "RATTLE_BIN": ""}):
            self.assertEqual(self.invoke("emit", "--prove"), 3)
        self.assertTrue((self.out / "src/main.rs").is_file())
        self.assertFalse(json.loads((self.out / "preview.json").read_text())["verified"])

    def test_overlapping_proof_outputs(self):
        with self.assertRaises(SystemExit):
            self.invoke("build", "-o", str(self.out / "proof/proved"))

    def test_parallel_and_input_identity(self):
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        for proof_digest, expected in ((digest, 0), ("wrong", 3)):
            proof_started = threading.Event()
            preview_done = threading.Event()
            def oracle(*args, **kwargs):
                proof_started.set()
                self.assertTrue(preview_done.wait(5))
                return dict(status="proved", message="fixture", source_hashes={str(self.path): proof_digest})
            def frontend(*args, **kwargs):
                self.assertTrue(proof_started.wait(5))
                crate = lower(*args, **kwargs)
                preview_done.set()
                return crate
            with patch("rattlec.cli.run_proof", oracle), patch("rattlec.cli.lower", frontend):
                self.assertEqual(self.invoke("emit", "--prove"), expected)

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_release_guards_and_mir(self):
        for expr, msg in (("n as u8", "cast to u8 failed"), ("(n + 1) as u8", "overflow"),
                          ("[0u8; 1][n as usize]", "index out of bounds")):
            self.path.write_text(f"fn g(n:u32) -> u8 {{ {expr} }} fn main() -> u8 {{ g(u32::MAX) }}")
            self.assertEqual(self.invoke("build", "--release", "--mir"), 0, self.log.getvalue())
            self.assertIn("fn g(", (self.out / "preview.mir").read_text())
            result = subprocess.run([self.out / "preview"], cwd=self.work, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(msg, result.stderr)

    @unittest.skipUnless(shutil.which("rustc"), "rustc required")
    def test_native_test_and_check(self):
        self.path.write_text("#[test] fn works() { assert_eq!(2+2,4); }")
        self.assertEqual(self.invoke("test"), 0)
        self.path.write_text("fn bad() { let x = 1; x = 2; }")
        self.assertEqual(self.invoke("check"), 1)
