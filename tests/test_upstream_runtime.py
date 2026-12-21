"""Execute pinned Rattle fixtures through the complete preview pipeline."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / 'fixtures/upstream/runtime'
RUSTC = shutil.which(os.environ.get('RUSTC', 'rustc'))


@unittest.skipUnless(RUSTC, 'native runtime requires rustc')
class UpstreamRuntimeTests(unittest.TestCase):
    def check_program(self, name, cases):
        with tempfile.TemporaryDirectory() as d:
            binary = Path(d) / 'program'
            build = subprocess.run(
                [sys.executable, '-m', 'rattlec', 'build', str(UPSTREAM / name),
                 '--out-dir', str(Path(d) / 'build'), '-o', str(binary)],
                cwd=ROOT, text=True, capture_output=True, timeout=90,
            )
            self.assertEqual(build.returncode, 0, build.stderr)
            for status, stdin, stdout, args, env in cases:
                with self.subTest(program=name, size=len(stdin), args=args):
                    result = subprocess.run(
                        [binary, *args], cwd=d, input=stdin, capture_output=True,
                        env={**os.environ, **env}, timeout=10,
                    )
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(result.stderr, b'')
                    self.assertEqual(result.stdout, stdout)

    def test_pinned_native_apis(self):
        for name, code in [
            ('earliest.rs', 0), ('exit_status.rt', 3), ('listed.rt', 42),
            ('listening.rt', 7), ('readers.rt', 7),
        ]:
            with self.subTest(name=name):
                self.check_program(name, [(code, b'', b'', [], {})])
