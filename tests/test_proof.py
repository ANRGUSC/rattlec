"""Protocol tests. Fake executables validate wiring and never establish Rattle proofs."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from rattlec.proof import LIBS, PIN, run_proof


class ProofDriverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="oracle test ")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.root = self.work / "checkout/rattle"
        (self.root / "build").mkdir(parents=True)
        (self.root / "MODULE.bazel").touch()
        (self.root / ".bazelversion").write_text("9.3.1")
        self.compiler = self.root / "build/rattle"
        self.script(self.compiler, "raise AssertionError('proof must invoke Bazel')\n")
        self.crate = self.work / "bank"
        self.src = self.crate / "src/main.rt"
        self.src.parent.mkdir(parents=True)
        self.src.write_text("fn main() -> u8 ensures { result ≡ 4 } { 4 }")
        self.out = self.work / "out"
        self.bazel = self.work / "bazel"
        self.script(self.work / "git", f"print('{PIN}')")
        env = patch.dict(os.environ, {
            "PATH": str(self.work) + os.pathsep + os.environ["PATH"],
            "XDG_CACHE_HOME": str(self.work / "cache"),
            "RATTLE_ROOT": "", "RATTLE_BIN": "",
        })
        env.start()
        self.addCleanup(env.stop)

    def script(self, path, code):
        path.write_text("#!/usr/bin/env python3\nfrom pathlib import Path\nimport sys\n" + code)
        path.chmod(0o755)

    def fake_bazel(self, checks=""):
        self.script(self.bazel, """
assert '--ignore_all_rc_files' in sys.argv and '--define=checked=off' in sys.argv
assert '--unproved' not in sys.argv
pkg, name = sys.argv[-1][2:].split(':')
p = Path(pkg)
assert 'proved = True' in (p/'BUILD.bazel').read_text()
assert 'local_path_override' in Path('MODULE.bazel').read_text()
""" + checks + """
binary = Path('bazel-bin') / pkg / name
binary.parent.mkdir(parents=True)
binary.write_text('fixture')
binary.chmod(0o755)
binary.with_suffix('.verdict').write_bytes(binary.read_bytes())
print('Bazel fixture ran')
""")

    def test_checked_build_uses_original_tree(self):
        sibling = self.src.parent / "other.rs"
        sibling.write_text("fn helper() {}")
        for folder in ("specs", "lemmas", "proofs"):
            (self.crate / folder).mkdir()
            (self.crate / folder / "Lib.antt").write_text(folder)
        (self.crate / "BUILD.bazel").write_text("malformed")
        self.fake_bazel("""
assert name == 'bank'
assert 'ensures' in (p/'src/main.rt').read_text()
for folder in ('specs', 'lemmas', 'proofs'):
    assert (p/folder/'Lib.antt').read_text() == folder
""")
        status = run_proof(self.crate, self.out, rattle_root=self.root.parent)
        self.assertEqual(status["status"], "proved", Path(status["log"]).read_text())
        self.assertFalse(status["automatic_tactic"])
        self.assertEqual(status["returncode"], 0)
        self.assertEqual(status["source_hashes"], {
            str(file): hashlib.sha256(file.read_bytes()).hexdigest() for file in (self.src, sibling)
        })
        self.assertEqual(Path(status["binary"]).read_text(), "fixture")
        self.assertEqual(json.loads((self.out / "status.json").read_text()), status)
        self.assertFalse(list(Path(status["cwd"]).glob("case_*")))
        self.assertEqual((self.crate / "BUILD.bazel").read_text(), "malformed")

    def test_standalone_rs(self):
        entry = self.work / "simple.rs"
        entry.write_text("fn main() {}")
        self.fake_bazel("assert (p/'src/simple.rs').read_text() == 'fn main() {}'")
        status = run_proof(entry, self.out, compiler=self.compiler)
        self.assertEqual(status["status"], "proved", Path(status["log"]).read_text())
        self.assertTrue(status["automatic_tactic"])

    def test_unproved_requires_interfaces_and_never_reports_proof(self):
        status = run_proof(self.src, self.out, compiler=self.compiler, unproved=True)
        self.assertEqual(status["status"], "unavailable")
        for name in LIBS:
            file = self.root / f"bazel-bin/library/{name}/{name}.rti"
            file.parent.mkdir(parents=True)
            file.touch()
        self.script(self.compiler, """
assert sys.argv[1:5] == ['build', '--unproved', '--crate-name', 'bank']
assert sys.argv[-1].endswith('/bank/src/main.rt,core,std')
assert sys.argv[-2].endswith('/std/std.rti')
assert (Path.cwd()/'build/rattle').is_file()
out = Path(sys.argv[sys.argv.index('--output') + 1])
out.write_text('unproved build')
out.chmod(0o755)
""")
        status = run_proof(self.src, self.out, compiler=self.compiler, unproved=True)
        self.assertEqual(status["status"], "unproved", Path(status["log"]).read_text())
        self.assertEqual(Path(status["binary"]).read_text(), "unproved build")
        from rattlec.cli import main
        self.fake_bazel()
        rc = main(["build", str(self.src), "--unproved", "--prove", "--compiler",
                   str(self.compiler), "--out-dir", str(self.out)])
        self.assertEqual(rc, 0)
        self.assertEqual((self.out / "unproved").read_text(), "unproved build")
        self.assertFalse(json.loads((self.out / "unproved.json").read_text())["verified"])
        self.assertEqual((self.out / "proof/proved").read_text(), "fixture")


    def test_failed_or_empty_build_cannot_reuse_binary(self):
        self.fake_bazel()
        first = run_proof(self.src, self.out, compiler=self.compiler)
        self.script(self.bazel, "print('src/main.rt:5: error', file=sys.stderr)\nsys.exit(1)")
        failed = run_proof(self.src, self.out, compiler=self.compiler)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["failure_kind"], "diagnostic")
        self.assertFalse(Path(first["binary"]).exists())
        self.script(self.bazel, "sys.exit(0)")
        empty = run_proof(self.src, self.out, compiler=self.compiler)
        self.assertEqual(empty["status"], "error")
        self.assertIsNone(empty["binary"])

    def test_timeout(self):
        self.script(self.bazel, "import time\ntime.sleep(20)")
        status = run_proof(self.src, self.out, compiler=self.compiler, timeout=.1)
        self.assertEqual(status["status"], "timeout")
        self.assertIsNone(status["binary"])

    def test_missing_or_wrong_toolchain(self):
        self.assertEqual(run_proof(self.src, self.out)["status"], "unavailable")
        self.script(self.work / "git", "print('unexpected revision')")
        self.assertEqual(run_proof(self.src, self.out, compiler=self.compiler)["status"], "unavailable")

    def test_unsupported_inputs(self):
        (self.src.parent / "main.rs").touch()
        self.assertEqual(run_proof(self.crate, self.out, compiler=self.compiler)["status"], "error")
        self.assertEqual(run_proof(self.work / "missing.rt", self.out)["status"], "error")

    def test_upstream_target_must_request_proof(self):
        package = self.root / "tests/programs/counter"
        (package / "src").mkdir(parents=True)
        entry = package / "src/main.rt"
        entry.write_text(self.src.read_text())
        self.script(self.bazel, """
assert Path.cwd() == Path('build/rattle').resolve().parent.parent
assert sys.argv[-1] == '//tests/programs/counter:counter'
out = Path('bazel-bin/tests/programs/counter/counter')
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text('fixture')
out.chmod(0o755)
""")
        build = package / "BUILD.bazel"
        build.write_text('program_test(name="counter", deps=["//library/os", "//library/std"])')
        for evidence in (None, b"different"):
            if evidence:
                (self.root / "bazel-bin/tests/programs/counter/counter.verdict").write_bytes(evidence)
            rejected = run_proof(entry, self.out, compiler=self.compiler, upstream_target=True)
            self.assertEqual(rejected["status"], "error")
            self.assertIsNone(rejected["binary"])
            self.assertIn("verdict", rejected["message"])
        (self.root / "bazel-bin/tests/programs/counter/counter.verdict").write_bytes(b"fixture")
        status = run_proof(entry, self.out, compiler=self.compiler, upstream_target=True)
        self.assertEqual(status["status"], "proved", Path(status["log"]).read_text())
        self.assertEqual(status["binary_sha256"], status["verdict_sha256"])
        build.write_text('program_test(name="counter", proved=False)')
        denied = run_proof(entry, self.out, compiler=self.compiler, upstream_target=True)
        self.assertEqual(denied["status"], "error")
        self.assertIsNone(denied["binary"])


@unittest.skipUnless(os.environ.get("RATTLEC_LIVE_PROOF") == "1", "requires pinned Rattle and Bazel")
class LiveProofTest(unittest.TestCase):
    def test_real_verdict_and_rejection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            entry = root / "live.rt"
            for claimed, expected in ((7, "proved"), (8, "failed")):
                entry.write_text(f"#[total]\nfn main() -> u8 ensures {{ result ≡ {claimed} }} {{ 7 }}\n")
                report = run_proof(entry, root / "proof", timeout=2400)
                print("claimed", claimed, "status", report["status"], "seconds", report["elapsed_s"], flush=True)
                print(Path(report["log"]).read_text()[-2500:], flush=True)
                self.assertEqual(report["status"], expected, Path(report["log"]).read_text()[-3000:])
                if expected == "failed":
                    self.assertEqual(report["failure_kind"], "diagnostic")
                    self.assertIsNone(report["binary"])
