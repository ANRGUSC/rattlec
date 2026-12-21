"""Unit and rustc integration tests for the executable AnTT fragment."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from rattlec.contracts import instrument


def clause(text, kind="ensures", line=7):
    return dict(kind=kind, text=text, line=line)


class ContractTests(unittest.TestCase):
    def test_entry_check_and_return_epilogue(self):
        checks = [clause("0 < x × x ≤ 42", "requires"), clause("result ≡ x + 1")]
        out = instrument("return x+1;", "x: u8", checks, "u8")
        self.assertEqual([c["status"] for c in checks], ["runtime", "runtime"])
        self.assertLess(out.index("requires failed"), out.index("return x"))
        self.assertGreater(out.index("ensures failed"), out.index("return x"))
        self.assertIn("(|| {return x+1;})()", out)
        self.assertIn("checked_add", out)
        self.assertEqual(out.count("assert!("), 2)

    def test_prestate_of_mutated_params_and_temporal_projections(self):
        checks = [clause("x.old < 10", "requires"), clause("x.new ≡ x.old + n"),
                  clause("n ≡ 1")]
        out = instrument("*x += n; n = 0;", "x: &mut u32, mut n: u32", checks)
        self.assertEqual(out.count("assert!("), 3)
        self.assertIn("let __rattlec_old_1_0 = ((*x) as u128)", out)
        self.assertIn("let __rattlec_old_1_1 = (n as u128)", out)
        self.assertIn("let __rattlec_old_2_0 = (n as u128)", out)
        self.assertLess(out.index("let __rattlec_old_2_0"), out.index("n = 0;"))

    def test_expressions(self):
        for expr, params, ret, expected in [
            ("result.0 + result.1 ≡ n", "n: u8", "(u8, u8)", "(__rattlec_result).0"),
            ("result ≤ length «data».now", "data: &'a [u16]", "usize", "<[_]>::len"),
            ("result ≡ length(v)", "v: Vec<(u8, u8)>", "usize", "::std::vec::Vec::len"),
            ("result ≡ length x.old ⊎ ⊥", "x: &mut [u8; 3]", "usize", " || false"),
            ("length x.now ≡ result", "x: &str", "usize", "::core::primitive::str::len"),
            ("x.len() == 1", "x: String", None, "::std::string::String::len"),
            ("result <ℤ pos 5 × result ≡ n +ℤ pos 1", "n: i32", "i32", "checked_add"),
            ("x ≤ 3 → (¬ (result ≠ true))", "x: u32", "bool", " || "),
            ("result ≡ -5", "", "i16", "(-5i128)"),
            ("result ≡ 3 - 8", "", "u8", "saturating_sub"),
            ("result ≡ 1 + 2 * 3 / 2 % 5", "", "u8", "checked_rem"),
        ]:
            with self.subTest(expr=expr):
                checks = [clause(expr)]
                out = instrument("todo!()", params, checks, ret)
                self.assertEqual(checks[0]["status"], "runtime", checks)
                self.assertIn(expected, out)

    def test_ghost_parameter_does_not_hide_scalar(self):
        checks = [clause("result ≡ x")]
        out = instrument("x", "ghost n: { 1 < 2 }, x: u8", checks, "u8")
        self.assertIn("assert!(", out)

    def test_never_splice_unsupported_predicates(self):
        for expr in ["specs.good x", "x ≡ ghost", "panic!()", "x.len() == 0",
                     "x.bad()", "length x", "x > 5; return false", "x ≡ 1 -- no",
                     "result > 0 λ run", "∃ x", "x.old ≡ 1", "x + 1", "x ≡ true",
                     "0 < x < 3", "(", "9" * 5000, "!" * 5000, "1" + " " * 5 + "1"]:
            with self.subTest(expr=expr):
                check = clause(expr)
                self.assertEqual(instrument("42", "x: u8", [check], "u8"), "42")
                self.assertEqual(check["status"], "proof-only")
                self.assertTrue(check["reason"])

    def test_metadata_and_effect_clauses(self):
        checks = [clause("⊥", k) for k in (
            "spec", "total_if", "canceled", "panics_only_if", "requires*", "ensures*", "always")]
        checks.append(dict(kind="requires", text="⊤", name="io"))
        metadata = dict(kind="total", status="metadata")
        out = instrument("return;", "", checks + [metadata])
        self.assertEqual(out, "return;")
        self.assertTrue(all(c["status"] == "proof-only" for c in checks))
        self.assertEqual(metadata["status"], "metadata")

    def test_bad_clause_does_not_leave_snapshot(self):
        checks = [clause("x ≡ ghost"), clause("result ≡ 2")]
        out = instrument("2", "x: u8", checks, "u8")
        self.assertNotIn("__rattlec_old", out)
        self.assertEqual(out.count("assert!("), 1)
        self.assertEqual(checks[0]["status"], "proof-only")
        self.assertEqual(checks[1]["status"], "runtime")

    def test_async_and_const(self):
        checks = [clause("result ≡ 2")]
        out = instrument("return 2;", "", checks, "u8", context="async")
        self.assertIn("(async {return 2;}).await", out)
        self.assertEqual(instrument("2", "", [clause("result ≡ 2")], "u8", context="const"), "2")


RUSTC = shutil.which(os.environ.get("RUSTC", "rustc"))


@unittest.skipUnless(RUSTC, "rustc required for executable contract tests")
class NativeContractTests(unittest.TestCase):
    def test_native(self):
        def fn(name, params, ret, body, checks):
            out = instrument(body, params, checks, ret)
            self.assertTrue(all(c["status"] == "runtime" for c in checks), checks)
            return f"fn {name}({params}) -> {ret} {{ {out} }}\n"

        src = fn("inc", "x: &mut u8", "()", "*x += 1;", [
            clause("x.old < 4", "requires"), clause("x.new ≡ x.old + 1")])
        src += fn("length", "v: Vec<u8>, s: &[u8]", "usize", "v.into_iter().count()+s.len()", [
            clause("result ≡ length v + length s.now")])
        src += fn("pair", "mut n: u8", "(u8,u8)", "let m=n; n=0; (n,m)", [
            clause("result.0 + result.1 ≡ n")])
        src += fn("check", "x: u8", "u8", "if x == 1 {return 1;} 2", [
            clause("result ≡ 2")])
        src += fn("maybe", "x: Option<u8>", "Option<u8>", "Some(x?)", [
            clause("⊥")])
        src += fn("signed", "x: i32", "bool", "x<0", [clause("result ≡ (x <ℤ pos 0)")])
        src += fn("wide", "x: u8", "bool", "true", [
            clause("x + 1 ≡ 256 × 0 - x ≡ 0")])
        src += fn("overflow", "x: u128", "()", "", [clause("x + 1 ≡ 0", "requires")])
        src += """
        fn main() {
            match std::env::args().nth(1).as_deref() {
                Some("overflow") => overflow(u128::MAX),
                Some("pre") => inc(&mut 5),
                Some("early") => { check(1); },
                Some("question") => { let _ = maybe(None); },
                _ => {
                    inc(&mut 2);
                    assert_eq!(length(vec![1,2], &[3]), 3);
                    assert_eq!(pair(9), (0,9));
                    assert_eq!(check(2), 2);
                    assert!(signed(-42));
                    assert!(wide(255));
                }
            }
        }"""
        with tempfile.TemporaryDirectory() as temp:
            rs, exe = Path(temp, "program.rs"), Path(temp, "program")
            rs.write_text(src)
            build = subprocess.run([RUSTC, "--edition=2021", "-O", str(rs), "-o", str(exe)],
                                   capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stderr)
            subprocess.run([exe], check=True, timeout=5)
            overflow = subprocess.run([exe, "overflow"], capture_output=True, text=True, timeout=5)
            self.assertNotEqual(overflow.returncode, 0)
            self.assertIn("contract arithmetic out of range", overflow.stderr)
            for opt, kind in [("pre", "requires"), ("early", "ensures"), ("question", "ensures")]:
                run = subprocess.run([exe, opt], capture_output=True, text=True, timeout=5)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(f"rattlec: {kind} failed at line 7", run.stderr)
