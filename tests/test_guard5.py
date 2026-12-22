"""Boundary guard semantics. Native controls and faults share one optimized build."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rattlec.frontend import erase
from rattlec.lower import lower


SOURCE = """#![dialect(Rust)]
fn bump(xs: &mut [u8], bad: bool)
    requires { (i : ℕ) → i < length xs.old → xs.old[i] < 255 }
    ensures { ∀ i < length xs.old → xs.new[i] ≡ xs.old[i] + 1 }
{
    for x in xs.iter_mut() { *x += 1; }
    if bad { xs[1] += 1; return; }
}
fn find(xs: &[u8])
    requires { ∃ i < length xs.now, xs.now[i] == 7 }
{}
fn step(x: &mut u8, bad: bool)
    invariant small { x < 9 }
    ensures { x.new > old(x) }
{ *x += if bad { 2 } else { 1 }; }
fn maybe(n: Option<u8>) -> Option<u8>
    ensures { (i : ℕ) → result ≡ Some i → i < 10 }
{ Some(n?) }
fn either(n: Result<usize, u8>) -> Result<usize, u8>
    ensures { (i : ℕ) → result ≡ Ok i → i < 10 }
    ensures { (e : ℕ) → result ≡ Err e → e < 2 }
{ n }
fn probe(xs: Vec<u8>, index: usize) -> u8
    ensures { result == xs[index] }
{ xs.into_iter().next().unwrap_or(0) }
fn limit(n: u128)
    requires { ∀ i < n → i < n }
{}
fn power(k: u128)
    requires { 0x1_0000 == 2 ^ 16 × 2 ^ k < 2 ^ usize_bits }
{}
fn main() {
    match std::env::args().nth(1).as_deref() {
        Some("input") => bump(&mut [0,255], false),
        Some("increment") => bump(&mut [0,1], true),
        Some("empty") => find(&[]),
        Some("missing") => find(&[0,6,8]),
        Some("pre") => step(&mut 9, false),
        Some("post") => step(&mut 7, true),
        Some("some") => { maybe(Some(10)); },
        Some("ok") => { let _ = either(Ok(10)); },
        Some("err") => { let _ = either(Err(2)); },
        Some("index") => { probe(vec![1], 1); },
        Some("snapshot") => { probe(vec![1; 65537], 0); },
        Some("pow") => power(128),
        Some("exponent") => power(1 << 32),
        Some("limit") => limit(65537),
        _ => {
            bump(&mut [], false);
            bump(&mut [1, 254], false);
            find(&[1, 7]);
            step(&mut 7, false);
            assert_eq!(maybe(None), None);
            assert_eq!(maybe(Some(9)), Some(9));
            assert_eq!(either(Ok(3)), Ok(3));
            assert_eq!(either(Err(1)), Err(1));
            assert_eq!(probe(vec![5, 6], 0), 5);
            limit(65536);
            power(3);
        }
    }
}
"""


class GuardTests(unittest.TestCase):
    def test_guard_metadata(self):
        rust, rows = erase(SOURCE)
        checks = [r for r in rows if r["kind"] in {"requires", "ensures", "invariant"}]
        self.assertTrue(all(r["status"] == "runtime" for r in checks), checks)
        self.assertEqual(checks[1]["guard"],
                         dict(site="normal-return", snapshots=2, quantifiers=1))
        self.assertEqual(checks[3]["guard"]["site"], "entry-and-normal-return")
        self.assertEqual(rust.count("invariant failed"), 2)
        self.assertEqual(rust.count("\n"), SOURCE.count("\n"))

    def test_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "main.rt")
            for clause in [
                "ensures { ∀ x < 3 → x < 3 }",
                "ensures { ∀ i < x → ∃ j < i, j < x }",
                "ensures { ∀ i < i → i < 1 }",
                "ensures { (i : ℕ) → i ≤ x → i < 3 }",
                "ensures { (i : ℕ) → result ≡ Err i → i < 3 }",
                "ensures { (i : ℕ) → result ≡ Some x → i < 3 }",
                "ensures { old(result) == 3 }",
                "ensures { old(xs.new[0]) == 3 }",
                "ensures { xs.old[true] == 0 }",
                "ensures { xs.old[0] == ghost }",
                "ensures { xs.old[0] == 1; panic!() }",
                "ensures { xs.old[0] == 1 × xs.new[0] }",
                "requires { old(x) == 1 }",
                "requires { 0x1__2 == x }",
                "requires { 0x100000000000000000000000000000000 == x }",
                "requires { 2 ^ -1 == 1 }",
                "invariant { xs.new[0] == 0 }",
                "invariant { result == 1 }",
                "invariant { y == 2 }",
            ]:
                with self.subTest(clause=clause):
                    src = ("fn f(x: usize, xs: &mut [u8], mut y: u8) -> Option<u8>\n"
                           + clause + "\n{ None }")
                    rust, rows = erase(src)
                    self.assertEqual(rows[0]["status"], "proof-only")
                    self.assertTrue(rows[0]["reason"])
                    self.assertNotIn("__rattlec_", rust)
                    self.assertNotIn("assert!", rust)
                    p.write_text(src)
                    with self.assertRaisesRegex(ValueError, "main.rt:2: .* needs a proof: .+"):
                        lower(p, strict=True)

    @unittest.skipUnless(shutil.which(os.environ.get("RUSTC", "rustc")), "rustc required")
    def test_optimized_mutations(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp, "main.rt")
            p.write_text(SOURCE)
            rs, exe = p.with_suffix(".rs"), p.with_suffix("")
            rs.write_text(lower(p, strict=True).units[Path("main.rs")])
            build = subprocess.run([os.environ.get("RUSTC", "rustc"), "--edition=2021",
                                    "-O", rs, "-o", exe], capture_output=True, text=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stderr)
            subprocess.run([exe], check=True, timeout=5)
            for mutation, message in [
                ("input", "requires failed at line 3"),
                ("increment", "ensures failed at line 4"),
                ("empty", "requires failed at line 10"),
                ("missing", "requires failed at line 10"),
                ("pre", "invariant failed at line 13 on entry"),
                ("post", "invariant failed at line 13 on return"),
                ("some", "ensures failed at line 17"),
                ("ok", "ensures failed at line 20"),
                ("err", "ensures failed at line 21"),
                ("index", "index out of bounds at line 24"),
                ("snapshot", "snapshot limit exceeded at line 24"),
                ("pow", "contract arithmetic out of range"),
                ("exponent", "contract exponent out of range"),
                ("limit", "quantifier limit exceeded at line 27"),
            ]:
                with self.subTest(mutation=mutation):
                    run = subprocess.run([exe, mutation], capture_output=True, text=True, timeout=5)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn("rattlec: " + message, run.stderr)
