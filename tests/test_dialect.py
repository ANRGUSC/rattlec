import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from rattlec.dialect import brace_macro_const_args, experimental_features, preferred_edition, reborrow_local_pins, rewrite_patterns


class DialectTests(unittest.TestCase):
    def test_macro_matchers(self):
        source = '''
macro_rules! both {
    ($whole:pat) => { 1 };
    ($($term:pat)|+) => { [$(stringify!($term)),+].len() };
}
macro_rules! whole { ($term:pat) => { stringify!($term) }; }
let text = "$p:pat |";
'''
        actual = rewrite_patterns(source)
        self.assertEqual(actual.count("pat_param"), 2)
        self.assertIn("($term:pat) => { stringify!", actual)
        self.assertIn('"$p:pat |"', actual)
        self.assertEqual(rewrite_patterns(actual), actual)

    def test_edition_and_features(self):
        self.assertEqual(preferred_edition({"root": 'fn gen() {}'}), "2021")
        self.assertEqual(preferred_edition({"root": 'fn main() {print!("gen")}'}), "2024")
        self.assertEqual(preferred_edition({"root": 'fn r#gen() {}'}), "2024")
        self.assertEqual(experimental_features({"root": 'use core::simd::prelude::*;'}), ["portable_simd"])
        self.assertEqual(experimental_features({"root": 'fn main(){println!("core::simd")}'}), [])
        self.assertEqual(experimental_features({"root": "#[thread_local] static X: u8 = 0;"}), ["thread_local"])

    def test_macro_const_fragments(self):
        s = "macro_rules! m { ($n:expr, $t:ty) => { type X = Outer<Inner<$n>, Box<$t>>; } }"
        r = brace_macro_const_args(s)
        self.assertIn("Inner<{ $n }>", r)
        self.assertIn("Box<$t>", r)
        self.assertEqual(brace_macro_const_args(r), r)

    def test_local_reborrow_without_unsafe(self):
        s = "fn poll_twice<T>(mut item: T) { send(&pin mut item); send(&pin mut item); }"
        result = reborrow_local_pins(s)
        self.assertIn("let mut item = ::core::pin::pin!(item);", result)
        self.assertEqual(result.count("item.as_mut()"), 2)
        self.assertNotIn("unsafe", result)
        borrowed = "fn f(mut x: &mut u8) { use_pin(&pin mut x); }"
        self.assertEqual(reborrow_local_pins(borrowed), borrowed)
        moved = "fn f(mut x: u8) { use_pin(&pin mut x); drop(x); }"
        self.assertEqual(reborrow_local_pins(moved), moved)

    @unittest.skipUnless(shutil.which("rustc"), "Rust compiler required")
    def test_edition_and_compatibility_cli(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            src = d / "main.rt"
            src.write_text('fn main() { let count = 300u16; assert!(count as u8 == 44); }')
            out = d / "out"
            for args, expected in (([], False), (["--compatibility"], True)):
                result = subprocess.run([sys.executable, "-m", "rattlec", "run", str(src),
                                         "--out-dir", str(out), *args], capture_output=True)
                self.assertEqual(result.returncode == 0, expected, result.stderr.decode())
            guarded = json.loads((out / "preview.json").read_text())
            unchecked = json.loads((out / "compatibility.json").read_text())
            self.assertFalse(guarded["unchecked_compatibility"])
            self.assertTrue(unchecked["unchecked_compatibility"])
            self.assertFalse(unchecked["verified"])
            self.assertEqual(unchecked["mode"], "compatibility")
            self.assertNotEqual(guarded["rust"], unchecked["rust"])
            self.assertNotEqual(guarded["artifact"], unchecked["artifact"])
            for flag in ("--strict", "--prove", "--unproved"):
                result = subprocess.run([sys.executable, "-m", "rattlec", "build", str(src),
                                         "--compatibility", flag], capture_output=True)
                self.assertEqual(result.returncode, 2)

    @unittest.skipUnless(shutil.which("rustc"), "Rust compiler required")
    def test_let_chain_and_old_pattern(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            src = d / "main.rs"
            src.write_text("fn main() { if let Some(x) = Some(3) && x > 2 { assert_eq!(x, 3); } }")
            out = d / "out"
            cmd = [sys.executable, "-m", "rattlec", "run", str(src), "--out-dir", str(out)]
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(json.loads((out / "preview.json").read_text())["edition"], "2024")
            src.write_text("fn main() { let (ref value,) = &(3,); assert_eq!(*value, 3); }")
            result = subprocess.run(cmd, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            report = json.loads((out / "preview.json").read_text())
            self.assertEqual(report["edition"], "2021")
            self.assertEqual(report["edition_fallback"], "match ergonomics")
