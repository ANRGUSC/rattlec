"""Regression cases from the full upstream fixture scan."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from rattlec.lower import _prepare


def rewrite(expr):
    return _prepare(expr, "test.rt", False, [])[0]


class CheckedOperands(unittest.TestCase):
    def test_prefix_and_postfix(self):
        for source in ["*x", "!test()", "!(p && q)", "-x.y", "**p", "*r.items[0]"]:
            with self.subTest(source=source):
                self.assertIn(f"try_from({source} )", rewrite(source + " as u8"))

    def test_only_right_operand_is_checked(self):
        for prefix in ("x - ", "x * ", "x & ", "flag && ", "f() - ", "0.."):
            with self.subTest(prefix=prefix):
                result = rewrite(prefix + "y as u16")
                self.assertTrue(result.startswith(prefix + "(<::core"))
                self.assertIn("try_from(y )", result)
        self.assertEqual(rewrite("x as i128 - y as i128").count("try_from"), 2)

    def test_ambiguous_cast_operands_rejected(self):
        for source in ("&ptr", "value? - x", "make!()"):
            with self.assertRaisesRegex(ValueError, "parenthesize"):
                rewrite(source + " as u8")

    def test_machine_width_integer_suffix(self):
        for source in ("(-3isize)", "1usize.rotate_left(5)", "12_usize", "2_isize"):
            self.assertEqual(rewrite(source), source)
        for source in ("3e5", "4E-2", "3.5", "1f32", "f64::NAN"):
            with self.assertRaisesRegex(ValueError, "floating point"):
                rewrite(source)

    @unittest.skipUnless(shutil.which("rustc"), "needs rustc")
    def test_execution_and_trap(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "main.rs"
            exe = Path(tmp) / "program"
            src.write_text(rewrite("""
fn main() {
    let p = &3u16;
    assert_eq!(*p as u8, 3);
    assert_eq!(7i128 - 8u64 as i128, -1);
    assert_eq!(!(true && false) as u8, 1);
    assert!(true && 9u16 as u8 == 9);
    let too_large = &300u16;
    let _ = *too_large as u8;
}
"""))
            subprocess.run(["rustc", "--edition=2021", src, "-o", exe], check=True)
            proc = subprocess.run([exe], capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn(b"rattlec: cast to u8 failed", proc.stderr)
