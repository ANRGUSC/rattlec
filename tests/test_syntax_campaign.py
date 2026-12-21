import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from rattlec.frontend import erase
from rattlec.lower import lower


class SyntaxCampaign(unittest.TestCase):
    def test_explicit_rattle_dialect(self):
        rust, notes = erase("#![dialect(Rattle)]\nfn f() {}", "x.rt")
        self.assertNotIn("dialect", rust)
        self.assertEqual(notes[0]["kind"], "dialect")

    def test_assembly_uses_reference_body_and_keeps_guard(self):
        source = """asm fn same(x: u8) -> u8
    requires { x < 5 }
    for "x86-64-v3" { specs.copy }
{
    x
}
fn main() -> u8 { same(3) }"""
        rust, notes = erase(source, "x.rt")
        self.assertNotIn("asm fn", rust)
        self.assertNotIn("specs.copy", rust)
        self.assertIn("assert!", rust)
        self.assertEqual([n["status"] for n in notes],
                         ["proof-only", "runtime", "proof-only"])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.rt"
            path.write_text(source)
            with self.assertRaisesRegex(ValueError, "assembly needs a proof"):
                lower(path, strict=True)

    def test_level_only_signature_preserves_runtime_arguments(self):
        source = """fn same<level l>(x: u8) -> u8
where
    l >= 1,
    logic l
    ensures { result ≡ x }
{ x }
fn main() -> u8 { same(7) }"""
        rust, notes = erase(source, "x.rt")
        self.assertNotIn("level l", rust)
        self.assertNotIn("logic l", rust)
        self.assertIn("assert!", rust)
        self.assertEqual([n["status"] for n in notes],
                         ["proof-only", "runtime"])

    def test_compatibility_numeric_relaxations_are_explicit_and_recorded(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.rt"
            path.write_text("fn main() -> u8 { let f: f64 = 5.0; 300u16 as u8 }")
            with self.assertRaisesRegex(ValueError, "non-NaN proof"):
                lower(path)
            crate = lower(path, compatibility=True)
            self.assertEqual({n["kind"] for n in crate.notes if n["status"] == "unchecked"},
                             {"float", "cast"})
            with self.assertRaisesRegex(ValueError, "needs a proof"):
                lower(path, compatibility=True, strict=True)
            self.assertIn("300u16 as u8", crate.units[Path("main.rs")])
            path.write_text("fn main() -> u8 { 300u16 as u8 }")
            self.assertIn("TryFrom", lower(path).units[Path("main.rs")])

    def test_rust_preamble_and_tool_skip(self):
        source = '\ufeff#!/usr/bin/env runner "/*\n#[formatter::skip]\nfn main() {}'
        rust, notes = erase(source, "x.rs")
        self.assertTrue(rust.startswith('\ufeff#!/usr/bin/env runner "/*'))
        self.assertNotIn("formatter", rust)
        self.assertEqual(rust.count("\n"), source.count("\n"))
        self.assertEqual(notes[0]["kind"], "tool-skip")

    def test_structural_drop_only(self):
        source = """struct T(u8);
impl Drop for T { fn drop(&mut self); }
struct U(u8);
impl Drop for U { fn drop(&mut self) { println!("{}", self.0); } }"""
        rust, notes = erase(source, "x.rt")
        self.assertNotIn("impl Drop for T", rust)
        self.assertIn("impl Drop for U", rust)
        self.assertEqual(notes[0]["status"], "proof-only")

    def test_crate_named_specs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "specs" / "src"
            root.mkdir(parents=True)
            path = root / "main.rt"
            path.write_text("fn main() {}")
            lower(path)
            path = root / "proofs" / "main.rt"
            path.parent.mkdir()
            path.write_text("fn main() {}")
            with self.assertRaisesRegex(ValueError, "proof and spec"):
                lower(path)

    def test_trait_object_affine_bound(self):
        source = "trait Gauge {}\nfn f(_x: Box<dyn Gauge + Drop>) {}"
        rust, notes = erase(source, "x.rt")
        self.assertNotIn("+ Drop", rust)
        self.assertEqual(notes[0]["status"], "proof-only")
        self.assertEqual(erase(source, "x.rs")[0], source)

    def test_local_path_staging_opt_in_and_no_escape(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "main.rs"
            path.write_text('#[path = "helper.rs"] mod other; fn main() { other::f(); }')
            (root / "helper.rs").write_text("pub fn f() {}")
            with self.assertRaisesRegex(ValueError, "path overrides"):
                lower(path)
            crate = lower(path, compatibility=True)
            self.assertIn(Path("helper.rs"), crate.units)
            self.assertEqual(len([n for n in crate.notes if n["status"] == "unchecked"]), 2)
            path.write_text('#[path = "../external.rs"] mod other; fn main() {}')
            with self.assertRaisesRegex(ValueError, "path overrides"):
                lower(path, compatibility=True)

    def test_slice_deref(self):
        source = """use core::ops::DerefSlice;
struct S([u8;2]);
impl DerefSlice for S {
    type Elem = u8;
    fn deref(&self) -> &[u8] { &self.0 }
}
fn head<T: DerefSlice<Elem = u8>>(x: &T) -> u8 { x[0] }"""
        rust, notes = erase(source, "x.rt")
        self.assertIn("type Target = [u8]", rust)
        self.assertIn("Deref<Target = [u8]>", rust)
        self.assertNotIn("DerefSlice", rust)

    def test_binder_docs_only(self):
        source = """struct S {
    #[doc = "kept"]
    f: for<#[doc = "gone"] 'a, #[doc = "also gone"] 'b> fn(&'a u8, &'b u8),
}"""
        rust, notes = erase(source, "x.rs")
        self.assertIn('doc = "kept"', rust)
        self.assertNotIn("gone", rust)
        self.assertEqual(len(notes), 2)

    def test_unit_return_function_pointer_before_macro_arrow(self):
        source = """macro_rules! ranks {
            ($($ty:ty => $rank:expr),*) => {
                $(const _: Option<$ty> = None;)*
            };
        }
        ranks!(fn() => 8);
        unknown!(fn() => 8);"""
        rust, _ = erase(source, "x.rt")
        self.assertIn("ranks!(fn() -> () => 8)", rust)
        self.assertIn("unknown!(fn() => 8)", rust)

    def test_keyed_by_is_proof_only(self):
        source = "#[keyed_by(Ord)]\nstruct Key<T: Ord>(T);"
        rust, notes = erase(source, "x.rt")
        self.assertNotIn("keyed_by", rust)
        self.assertIn("T: Ord", rust)
        self.assertEqual(notes[0]["status"], "proof-only")

    @unittest.skipUnless(shutil.which("rustc"), "native Rust compiler required")
    def test_nested_checked_casts_preserve_inner_failure(self):
        source = """fn main() -> u8 {
            let vals = [7u32, 300];
            let first = vals[0u16 as usize] as u8;
            assert_eq!(first, 7);
            let _ = vals[1] as u8 as u32;
            0
        }"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "x.rt"
            path.write_text(source)
            rust = root / "main.rs"
            rust.write_text(lower(path).units[Path("main.rs")])
            exe = root / "program"
            subprocess.run(["rustc", "--edition=2021", str(rust), "-o", str(exe)], check=True)
            result = subprocess.run([str(exe)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"cast to u8 failed", result.stderr)

    @unittest.skipUnless(shutil.which("rustc"), "native Rust compiler required")
    def test_native_level_and_assembly_reference_body(self):
        source = """asm fn same<level l>(x: u8) -> u8
where l >= 1, logic l
    requires { x < 10 }
    for "x86-64-v3" { specs.copy }
{ x }
fn main() -> u8 { same(7) }"""
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            path = root / "x.rt"
            path.write_text(source)
            crate = lower(path)
            rust = root / "main.rs"
            rust.write_text(crate.units[Path("main.rs")])
            exe = root / "program"
            subprocess.run(["rustc", "--edition=2021", str(rust),
                            "-F", "unsafe-code", "-o", str(exe)], check=True)
            self.assertEqual(subprocess.run([str(exe)]).returncode, 7)
