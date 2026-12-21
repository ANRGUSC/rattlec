import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from rattlec.lower import lower
from rattlec.named import erase_unused_named_impls
from rattlec.tls import lower_tls
from rattlec.pinvalue import lower_pin_values


class NamedImplCompatibility(unittest.TestCase):
    def test_closed_unreferenced_private_only(self):
        for decl, erased in [
            ("impl T for S as Name {}", True),
            ("pub impl T for S as Name {}", False),
            ("impl T for S as Name {} fn f<X: T>() {} fn main() { f::<Name>(); }", False),
            ("impl T for S as Name {} mod other;", False),
            ("macro_rules! define { () => {} } impl T for S as Name {}", False),
            ("items!(impl T for S as Name {});", False),
        ]:
            with self.subTest(decl=decl):
                notes = []
                result = erase_unused_named_impls(decl, "main.rt", notes)
                self.assertEqual("as Name" not in result, erased)
                self.assertEqual(bool(notes), erased)


class NativeTLSCompatibility(unittest.TestCase):
    def test_scalar_zero_and_unknown_type(self):
        source = """use std::sync::atomic::AtomicU32;
struct Local { value: u8, count: AtomicU32 }
#[thread_local]
static VALUE: Local;
#[thread_local]
static UNKNOWN: String;"""
        notes = []
        result = lower_tls(source, "main.rt", notes)
        self.assertIn("Local { value: 0, count: AtomicU32::new(0) }", result)
        self.assertIn("static UNKNOWN: String;", result)
        self.assertEqual(len(notes), 1)

    def test_dep_stage_not_lowered(self):
        source = "#[thread_local(uses(Global))]\nstatic ITEM: ThreadLocal<T>;"
        self.assertEqual(lower_tls(source, "main.rt", []), source)

    @unittest.skipUnless(shutil.which("rustc"), "native Rust compiler required")
    def test_worker_drop_but_not_main_drop(self):
        source = """use std::thread_local::{self, ThreadLocal};
struct Noisy(u8);
impl Drop for Noisy { fn drop(&mut self) { println!("{}", self.0); } }
#[thread_local]
static SLOT: ThreadLocal<Noisy>;
fn store(n: u8) {
    let _ = unsafe {
        thread_local::replace(&raw const SLOT, Some(Noisy(n)),
           thread_local::destroy::<Noisy>, thread_local::stage(&raw const SLOT))
    };
}
fn main() {
    store(1);
    std::thread::spawn(|| store(2)).join().unwrap();
}"""
        notes = []
        rust = lower_tls(source, "main.rt", notes)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["status"], "unchecked")
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "main.rs"
            p.write_text(rust)
            exe = Path(d) / "program"
            subprocess.run(["rustc", "--edition=2021", p, "-o", exe], check=True)
            result = subprocess.run([exe], capture_output=True, check=True)
            self.assertEqual(result.stdout, b"2\n")

    def test_opt_in_only(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "main.rt"
            p.write_text("#[thread_local]\nstatic VALUE: u8;\nfn main() {}")
            self.assertIn("static VALUE: u8;", lower(p).units[Path("main.rs")])
            compiled = lower(p, compatibility=True)
            self.assertIn("static VALUE: u8 = 0;", compiled.units[Path("main.rs")])
            with self.assertRaisesRegex(ValueError, "thread-local needs a proof"):
                lower(p, compatibility=True, strict=True)


class PinnedValuesCompatibility(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustc"), "native Rust compiler required")
    def test_read_only_pinned_receiver_and_parameter(self):
        source = """struct Fixed(u8, std::marker::PhantomPinned);
impl Fixed {
    fn read(pin self) -> u8 { self.0 }
}
fn read(pin item: Fixed) -> u8 { item.0 }
fn main() {
    let f: fn(Fixed) -> u8 = Fixed::read;
    assert_eq!(f(Fixed(7, std::marker::PhantomPinned)), 7);
    assert_eq!(read(Fixed(2, std::marker::PhantomPinned)), 2);
}"""
        notes = []
        rust = lower_pin_values(source, "main.rt", notes)
        self.assertEqual(len(notes), 2)
        self.assertNotIn("pin self", rust)
        self.assertIn("pin!(self)", rust)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "main.rs"
            p.write_text(rust)
            exe = Path(d) / "program"
            subprocess.run(["rustc", "--edition=2021", p, "-o", exe], check=True)
            subprocess.run([exe], check=True)

    def test_unsupported_use_not_flattened(self):
        for source in ["fn f(pin x: T) -> T { x }",
                       "impl T { fn f(pin self) { consume(self); } }",
                       "items!(fn f(pin x: T) -> u8 { x.0 });"]:
            with self.subTest(source=source):
                self.assertEqual(lower_pin_values(source, "main.rt", []), source)
