"""Runtime path rewriting and end-to-end checks against rustc."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from rattlec.runtime import adapt, needs_runtime


ROOT = Path(__file__).resolve().parents[1]
RUSTC = shutil.which(os.environ.get("RUSTC", "rustc"))


class AdaptTests(unittest.TestCase):
    def test_token_paths_and_shadowing(self):
        code = '''
use ::std::thread as t;
use std::{marker::{Owns, PhantomData}, sync::Mutex};
use core::process;
use my::std::thread;
use ::std::lang::rust::native::thread;
fn main() -> u8 {
    // std::thread::join
    let _ = r#"std::sync::Mutex"#;
    t::join(|| 42, || 7);
    0
}
'''
        out = adapt(code, include_runtime=False)
        self.assertIn('use crate::__rattlec_std::thread as t;', out)
        self.assertIn('use crate::__rattlec_std::{marker::{Owns, PhantomData}, sync::Mutex};', out)
        self.assertIn('use crate::__rattlec_std::process;', out)
        self.assertIn('use my::std::thread;', out)
        self.assertIn('// std::thread::join', out)
        self.assertIn('r#"std::sync::Mutex"#', out)
        self.assertEqual(out.count('fn main()'), 1)
        self.assertIn('fn __rattlec_main() -> u8', out)
        self.assertIn('ExitCode::from(__rattlec_main())', out)

    def test_dialect_and_child(self):
        code = '''use std::sync::Mutex;
use std::lang::rust::native::thread;
fn main() -> u8 { 7 }'''
        out = adapt(code, is_root=False, rust_dialect=True)
        self.assertIn('use std::sync::Mutex;', out)
        self.assertIn('use crate::__rattlec_std::lang::rust::native::thread;', out)
        self.assertIn('fn main() -> u8', out)
        self.assertNotIn('mod __rattlec_std', out)
        self.assertNotIn('__rattlec_main', out)
        self.assertFalse(needs_runtime('fn main() -> u8 { 7 }'))
        self.assertTrue(needs_runtime(code))

    def test_nested_main_and_drop_trait(self):
        code = '''mod nested { fn main() -> u8 { 1 } }
fn run<T: Drop + Send, U: Clone + Drop>() {}
impl Drop for Foo { fn drop(&mut self) {} }
fn main() {}'''
        out = adapt(code, include_runtime=False)
        self.assertEqual(out.count('crate::__rattlec_std::marker::Affine'), 2)
        self.assertIn('impl Drop for Foo', out)
        self.assertNotIn('__rattlec_main', out)
        self.assertEqual(adapt(code, rust_dialect=True, include_runtime=False), code)


@unittest.skipUnless(RUSTC, "rustc needed for runtime integration")
class NativeRuntimeTests(unittest.TestCase):
    def compile(self, src, *, run=True, rust_dialect=False):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'main.rs'
            binary = Path(d) / 'program'
            path.write_text(adapt(src, rust_dialect=rust_dialect), encoding='utf-8')
            build = subprocess.run(
                [RUSTC, '--edition=2021', '-Funsafe-code', '-Cpanic=abort',
                 '-Coverflow-checks=yes', str(path), '-o', str(binary)],
                text=True, capture_output=True, timeout=60,
            )
            self.assertEqual(build.returncode, 0, build.stderr)
            if run:
                return subprocess.run([binary], text=True, capture_output=True, timeout=10, cwd=d)

    def test_threads_and_exit(self):
        result = self.compile('''
use std::thread;
use std::sync::{atomic::{AtomicBool, Ordering::*}, Leveled, Mutex};
fn main() -> u8 {
    let value: Mutex<u8, Leveled> = Mutex::with_level(1);
    let flag = AtomicBool::new(false);
    let parent = thread::current().id();
    let (a,b) = thread::join(|| {
        assert_ne!(thread::current().id(), parent);
        let mut guard = value.lock();
        *guard += 2;
        guard.unlock();
        assert!(!flag.fetch_not(Relaxed));
        3
    }, || {
        assert_eq!(thread::current().id(), parent);
        *value.lock() += 3;
        4
    });
    assert_eq!(flag.compare_exchange_weak(true, false, Relaxed, Relaxed), Ok(true));
    thread::spawn(move || a + b).join() + value.into_inner()
}
''')
        self.assertEqual(result.returncode, 13, result.stderr)

    def test_empty_slot_trap(self):
        result = self.compile('''
use std::slot;
fn main() {
    let mut data: [slot::Slot<String>; 1] = slot::empty_array();
    data[0].put("hello".to_string());
    assert_eq!(data[0].take(), "hello");
    data[0].take();
}
''')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('take from empty slot', result.stderr)

    def test_native_dialect_mutex(self):
        result = self.compile((ROOT / 'fixtures/upstream/mutex.rs').read_text(), rust_dialect=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '200\n201\n[1, 2]\n')

    def test_design_demos_and_bounded_run(self):
        from rattlec.frontend import erase
        for name in ('starvation', 'livelock', 'threads'):
            with self.subTest(name=name):
                code, _ = erase((ROOT / f'examples/{name}.rt').read_text())
                result = self.compile(code, run=name == 'threads')
                if result:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, 'locked=100 atomic=100 combined=200\n')
