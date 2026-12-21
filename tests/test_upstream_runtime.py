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
            ('linear.rt', 0), ('emptied.rt', 7), ('ls.rt', 1),
            ('earliest.rs', 0), ('exit_status.rt', 3), ('listed.rt', 42),
            ('listening.rt', 7), ('readers.rt', 7),
        ]:
            with self.subTest(name=name):
                self.check_program(name, [(code, b'', b'', [], {})])

    def test_streams(self):
        for name in ('ended.rt', 'transfers.rt'):
            self.check_program(name, [(0, b'', b'\n', [], {})])
        payloads = [b'', b'\x00\xff\n', bytes(range(256)) * 80]
        for name in ('cat.rt', 'vectored.rt'):
            self.check_program(name, [(0, data, data, [], {}) for data in payloads])
        self.check_program('buffer_lists.rt', [
            (4, b'', b'', [], {}),  # upstream empty-input verdict
            (0, b'x' * 1025, b'', [], {}),
        ])

    def test_argument_and_environment_bytes(self):
        self.check_program('echo.rt', [
            (0, b'', b'', [], {}),
            (0, b'', b'a\n\n\xff\n', [b'a', b'', b'\xff'], {}),
        ])
        self.check_program('variable.rt', [
            (0, b'', b'', [], {'MODE': ''}),
            (90, b'', b'', [], {'MODE': 'Zebra'}),
            (255, b'', b'', [], {'MODE': b'\xff'}),
        ])

    def test_destroy_empty_guard(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'nonempty.rt'
            src.write_text('fn main() { let v = vec![1u8]; v.destroy_empty(); }')
            result = subprocess.run(
                [sys.executable, '-m', 'rattlec', 'run', str(src),
                 '--out-dir', str(Path(d) / 'build')],
                cwd=ROOT, text=True, capture_output=True, timeout=90,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('destroy_empty requires an empty collection', result.stderr)
