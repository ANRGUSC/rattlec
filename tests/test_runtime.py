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

    def test_linux_path_only(self):
        code = "use std::os::linux; use std::os::unix::fs::FileExt;"
        self.assertTrue(needs_runtime(code))
        for dialect in (True, False):
            out = adapt(code, rust_dialect=dialect, include_runtime=False)
            self.assertIn("use crate::__rattlec_linux::linux;", out)
            self.assertIn("use std::os::unix::fs::FileExt;", out)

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

    def test_shared_file_read_write_seek(self):
        result = self.compile("""
use std::fs::{File, OpenOptions};
use std::io::{Read, Write, Seek, SeekFrom};
use std::thread;
fn main() {
    let file = OpenOptions::new().read(true).write(true).create_new(true).open("shared").unwrap();
    let mut reference = &file;
    reference.write_all(b"abcdef").unwrap();
    reference.seek(SeekFrom::Start(0)).unwrap();
    thread::scope(|scope| scope.spawn(|| {
        let mut borrowed = &file;
        let mut bytes = [0; 6];
        borrowed.read_exact(&mut bytes).unwrap();
        assert_eq!(&bytes,b"abcdef");
    }).join());
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_logged_files_and_directory_entries(self):
        result = self.compile("""
use std::fs::{File, OpenOptions};
use std::fs::logged::{Logged, Names};
use std::os::unix::fs::{FileExt, OpenOptionsExt};
fn main() {
    File::create_dir("directory").unwrap();
    let mut file = File::create("directory/data").unwrap();
    file.write(b"abc").unwrap();
    file.write_all_at(b"X", 1).unwrap();
    assert_eq!(Logged::position(&mut file).unwrap(), 3);
    file.close().unwrap();
    let mut file = File::open("directory/data").unwrap();
    let mut bytes = [0; 3];
    assert_eq!(file.read(&mut bytes).unwrap(), 3);
    assert_eq!(&bytes, b"aXc");
    assert_eq!(Logged::metadata(&mut file).unwrap().len(), 3);
    drop(file);
    let mut dir = File::open("directory").unwrap();
    let mut buf = [0; 24];
    let mut names = Vec::new();
    loop {
        let n = Logged::read_entries(&mut dir, &mut buf).unwrap();
        if n == 0 { break; }
        names.extend(Names::new(&buf[..n]).map(|name| name.to_vec()));
    }
    names.sort();
    assert_eq!(names, [b".".to_vec(), b"..".to_vec(), b"data".to_vec()]);
    File::remove("directory/data").unwrap();
    File::remove_dir("directory").unwrap();
    for flags in [0o20000, 0o40000, -1] {
        assert_eq!(OpenOptions::new().read(true).custom_flags(flags).open("/dev/null").unwrap_err().kind(),
            std::io::ErrorKind::InvalidInput);
    }
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_logged_streams(self):
        result = self.compile("""
use std::{io::{self, Write}, fs::logged::Printer};
fn main() {
    let mut printer = Printer::new(io::stdout_session());
    printer.write_all(b"hello").unwrap();
    printer.into_inner().end();
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'hello')

    def test_zeroable_slots_and_heap(self):
        result = self.compile("""
use std::vec::Zeroable;
use std::slot::Slots;
#[global_allocator]
static HEAP: std::alloc::Heap = std::alloc::Heap;
#[derive(Clone, Copy, PartialEq, Debug)]
struct Word(u8);
impl Zeroable for Word {
    fn zeroed() -> Self { Word(0) }
    fn zeroed_vec(len: usize) -> Vec<Self> { vec![Word(0); len] }
}
fn main() {
    let mut words = vec![Word(1); 2];
    words.extend_zeroed(4);
    assert_eq!(words, [Word(1), Word(1), Word(0), Word(0), Word(0), Word(0)]);
    assert_eq!(Vec::<u8>::zeroed(3), [0, 0, 0]);
    let mut slots = Slots::from_vec(vec![1, 2, 3]);
    assert_eq!(*slots.at(1), 2);
    assert_eq!(slots.take(0), 1);
    slots.put(0, 4);
    assert_eq!(slots.into_vec(3), [4, 2, 3]);
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_promise_wait_before_and_after_notification(self):
        result = self.compile("""
use std::sync::{Condvar, promise::{Brand, Branded, with_brand}};
use std::thread;
struct Work;
impl Branded<()> for Work {
    fn run<B: 'static>(self, brand: Brand<B>) {
        let mut event = Condvar::new();
        let (promise, waiter, mut flag) = event.promise(brand);
        let (mut left, mut right) = waiter.split();
        thread::join(move || {
            left.sleep();
        }, move || {
            promise.notify_all(&mut flag);
            right.sleep();
            assert!(right.finds_set(&mut flag));
        });
    }
}
fn main() { with_brand(Work); }
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_maybe_nan_and_float_casts(self):
        result = self.compile("""
use core::num::{MaybeNan, casts::FloatCast};
const NAN: MaybeNan<f64> = MaybeNan::new(f64::NAN);
fn main() {
    let x = MaybeNan::<f32>::new(-4.0);
    let y = MaybeNan::new(4.0);
    assert!(x.sqrt().is_nan() && NAN.is_nan());
    assert_eq!(y.sqrt(), 2.0);
    let a: u8 = x.cast();
    let b: i32 = y.cast();
    let c: MaybeNan<f64> = NAN.cast();
    assert!(a == 0 && b == 4 && c.is_nan());
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_positional_vectors_preserve_stream_cursors(self):
        src = """
use std::io::{self, IoSlice, IoSliceMut};
fn main() {
    let mut first = [0; 2];
    let mut second = [0; 3];
    let n = io::read_vectored_at(0, &mut [IoSliceMut::new(&mut first),
        IoSliceMut::new(&mut second)], 2).unwrap();
    assert_eq!(n, 4);
    assert_eq!(&first, b"cd");
    assert_eq!(&second[..2], b"ef");
    assert_eq!(io::read(0, &mut first).unwrap(), 2);
    assert_eq!(&first, b"ab");
    assert_eq!(io::write_vectored_at(1, &[IoSlice::new(b"cd"), IoSlice::new(b"e")], 2), Ok(3));
    assert_eq!(io::write_vectored_with(1, &[IoSlice::new(b"ab")], usize::MAX, 2), Ok(2));
    assert_eq!(io::write_vectored_with(1, &[IoSlice::new(b"f")], 0, 16), Ok(1));
}
"""
        with tempfile.TemporaryDirectory() as d:
            directory = Path(d)
            path, binary = directory / 'main.rs', directory / 'program'
            path.write_text(adapt(src))
            build = subprocess.run([RUSTC, '--edition=2021', '-Funsafe-code', str(path),
                                    '-o', str(binary)], capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            (directory / 'input').write_bytes(b'abcdef')
            with (directory / 'input').open('rb') as inp, (directory / 'output').open('wb') as out:
                run = subprocess.run([binary], stdin=inp, stdout=out, stderr=subprocess.PIPE, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual((directory / 'output').read_bytes(), b'abcdef')

    def test_fallible_vector_and_string_growth(self):
        result = self.compile("""
use std::alloc::AllocError;
fn grow() -> Result<Vec<u8>, AllocError> {
    let mut v = vec![1u8];
    v.try_extend_from_copies(&[2])?;
    v.try_insert(2, 3).unwrap();
    v.try_resize(4, 4)?;
    let before = v.clone();
    assert!(v.try_resize(usize::MAX, 0).is_err());
    assert_eq!(v, before);
    Ok(v)
}
fn main() {
    assert_eq!(grow().unwrap(), [1, 2, 3, 4]);
    let mut s = String::new();
    s.try_push_str("ok").unwrap();
    s.try_push('é').unwrap();
    assert_eq!(s, "oké");
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fold_hasher_word_and_byte_encoding(self):
        result = self.compile("""
use std::hash::{FoldHasher, Hasher};
fn main() {
    let mut h = FoldHasher::default();
    let key = 0x1234_5678_9abc_def0u64;
    h.write_u64(key);
    let product = u128::from(key ^ 0x243f6a8885a308d3) *
        u128::from(0x9e3779b97f4a7c15u64 ^ 16);
    assert_eq!(h.finish(), (product as u64) ^ ((product >> 64) as u64));
    let mut a = FoldHasher::default();
    let mut b = FoldHasher::default();
    a.write_u16(0x4321);
    b.write(&[0x21, 0x43]);
    assert_eq!(a.finish(), b.finish());
    let mut c = FoldHasher::default();
    let mut d = FoldHasher::default();
    c.write_u128(u128::from(key));
    let mut bytes = [0u8; 16];
    bytes[..8].copy_from_slice(&key.to_le_bytes());
    d.write(&bytes);
    assert_eq!(c.finish(), d.finish());
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_custom_hash_queries(self):
        result = self.compile("""
use std::collections::HashMap;
use std::hash::{Hash, Hasher};
use std::lang::rust::collections::LooseEquivalent;
struct Key(u8);
impl Hash for Key {
    fn hash<H: Hasher>(&self, state: &mut H) { self.0.hash(state); }
}
impl LooseEquivalent<u8> for Key {
    fn equivalent(&self, key: &u8) -> bool { self.0 == *key }
}
fn main() {
    let mut map = HashMap::from([(2, 10), (3, 20)]);
    assert_eq!(map.get(Key(3)), Some(&20));
    assert_eq!(map.get(Key(4)), None);
    *map.get_mut(Key(2)).unwrap() += 1;
    assert_eq!(map.remove(Key(2)), Some(11));
    assert!(!map.contains_key(Key(2)));
    assert_eq!(map.into_native().get(&3), Some(&20));
}
""", rust_dialect=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fallible_thread_builder(self):
        result = self.compile("""
use std::thread::{self, Builder};
fn main() {
    let child = Builder::new().stack_size(1 << 20).spawn(|| 42).unwrap();
    assert_eq!(child.join(), 42);
    let mut local = 0;
    thread::scope(|scope| {
        Builder::new().spawn_scoped(scope, || local = 7).unwrap().join();
    });
    assert_eq!(local, 7);
}
""")
        self.assertEqual(result.returncode, 0, result.stderr)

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

    def test_scoped_bounded_queue(self):
        from rattlec.frontend import erase
        code, _ = erase((ROOT / 'examples/bounded_queue.rt').read_text())
        result = self.compile(code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'delivered=256\n')

    def test_notify_before_wait_and_scope_drop(self):
        result = self.compile('''
use std::sync::{Condvar, Mutex};
use std::thread;
fn main() {
    let event = Condvar::new();
    let counter = Mutex::with_level(0u32);
    let guard = counter.lock();
    let pending = event.listen();
    guard.unlock();
    event.notify_one();
    pending.wait();
    thread::scope(|s| {
        for _ in 0..8 {
            drop(s.spawn(|| { *counter.lock() += 1; }));
        }
        let child = s.spawn_with_stack(1024 * 1024, || 42);
        let _ = child.is_finished();
        assert_eq!(child.join(), 42);
    });
    assert_eq!(counter.into_inner(), 8);
}
''')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_host_rendezvous_and_disconnect(self):
        # The pinned plain Rattle std has no mpsc module. This is Rust interop.
        result = self.compile('''
use std::sync::mpsc::{sync_channel, TrySendError};
use std::thread;
fn main() {
    let (tx, rx) = sync_channel(0);
    assert_eq!(tx.try_send(0), Err(TrySendError::Full(0)));
    let producer = thread::spawn(move || tx.send(23));
    assert_eq!(rx.recv().unwrap(), 23);
    producer.join().unwrap();
    assert!(rx.recv().is_err());
}
''', rust_dialect=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_concurrent_readers_block_writer_and_reuse_barrier(self):
        result = self.compile('''
use std::sync::{Barrier, RwLock, TryLockError};
use std::thread;
fn main() {
    let mut data = RwLock::new(7);
    *data.get_mut() += 1;
    let gate = Barrier::new(5);
    thread::scope(|s| {
        for _ in 0..4 {
            s.spawn(|| {
                let read = data.read();
                gate.wait();
                assert_eq!(*read, 8);
                gate.wait();
                drop(read);
            });
        }
        gate.wait();
        assert_eq!(*data.try_read().unwrap(), 8);
        assert!(matches!(data.try_write(), Err(TryLockError::WouldBlock)));
        gate.wait();
    });
    *data.try_write().unwrap() += 1;
    let writer = data.write();
    thread::join(|| {
        assert!(matches!(data.try_read(), Err(TryLockError::WouldBlock)));
    }, || {});
    drop(writer);
    assert_eq!(data.into_inner(), 9);
    let leveled = RwLock::with_level(12);
    *leveled.write() += 3;
    assert_eq!(*leveled.read(), 15);
}
''')
        self.assertEqual(result.returncode, 0, result.stderr)
