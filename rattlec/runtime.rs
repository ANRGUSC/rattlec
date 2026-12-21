// Appended once per crate. Local definitions override the host's glob exports.
#[allow(dead_code, unused_imports)]
pub mod __rattlec_std {
    pub use ::std::*;

    pub mod lang {
        pub mod rust {
            pub mod native {
                pub use crate::__rattlec_std::{sync, thread};
                pub use ::std::borrow::Borrow;
                pub use ::std::cmp::{Eq, Ord, PartialEq, PartialOrd};
                pub use ::std::hash::Hash;
                pub use ::std::collections::{BTreeMap, BTreeSet, BinaryHeap, HashMap, HashSet, btree_map};
                pub use ::std::collections::binary_heap::PeekMut;
                pub use ::std::collections::hash_map::{Entry, ExtractIf, OccupiedEntry, VacantEntry};
            }
        }
    }

    pub mod preview_prelude {
        pub use ::std::process::abort;
        #[cfg(unix)]
        pub use ::std::os::unix::ffi::OsStrExt;
        use ::std::collections::{BTreeMap, HashMap, LinkedList, VecDeque};

        // Upstream's linear containers may be consumed without dropping
        // elements exactly when empty. Check the precondition before drop.
        pub trait DestroyEmpty: Sized {
            fn destroy_empty(self);
        }
        macro_rules! empty_impl {
            ($name:ident < $($param:ident),+ >) => {
                impl<$($param),+> DestroyEmpty for $name<$($param),+> {
                    fn destroy_empty(self) {
                        assert!(self.is_empty(), "rattlec: destroy_empty requires an empty collection");
                    }
                }
            };
        }
        empty_impl!(Vec<T>);
        empty_impl!(LinkedList<T>);
        empty_impl!(VecDeque<T>);
        empty_impl!(BTreeMap<K, V>);
        empty_impl!(HashMap<K, V, S>);
    }

    pub mod marker {
        pub use ::std::marker::*;

        // Proof-only markers. No unsafe operation relies on these implementations.
        pub trait Model {}
        // Call restrictions are checked only by the upstream proof compiler.
        pub trait Unconditional {}
        impl<T: ?Sized> Unconditional for T {}
        #[cfg(not(rattlec_allow_unsafe))]
        pub trait Owns {}
        #[cfg(rattlec_allow_unsafe)]
        pub unsafe trait Owns {}
        pub trait Affine {}
        impl<T: ?Sized> Affine for T {}
    }

    // Safe host streams only. Never open, own or borrow a raw descriptor
    // supplied by a preview program. Buffered Rust streams are not a syscall log.
    pub mod io {
        pub use ::std::io::*;

        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub struct Errno(pub u16);

        fn errno(error: Error) -> Errno {
            // EIO when the host library has no Linux errno to forward.
            Errno(error.raw_os_error().and_then(|n| u16::try_from(n).ok()).unwrap_or(5))
        }

        pub fn read(file: u32, buffer: &mut [u8]) -> ::std::result::Result<usize, Errno> {
            if file != 0 { return Err(Errno(9)); }
            if buffer.is_empty() { return Ok(0); }
            stdin().lock().read(buffer).map_err(errno)
        }

        pub fn read_vectored(file: u32, buffers: &mut [IoSliceMut<'_>])
            -> ::std::result::Result<usize, Errno>
        {
            if file != 0 { return Err(Errno(9)); }
            if buffers.iter().take(1024).all(|s| s.is_empty()) { return Ok(0); }
            let mut input = stdin().lock();
            let available = input.fill_buf().map_err(errno)?;
            let mut count = 0;
            for slice in buffers.iter_mut().take(1024) {
                let n = slice.len().min(available.len() - count);
                slice[..n].copy_from_slice(&available[count..count + n]);
                count += n;
                if count == available.len() { break; }
            }
            input.consume(count);
            Ok(count)
        }

        fn output<T>(file: u32, operation: impl FnOnce(&mut dyn Write) -> Result<T>) -> Result<T> {
            match file {
                1 => {
                    let mut out = stdout().lock();
                    let result = operation(&mut out)?;
                    out.flush()?;
                    Ok(result)
                }
                2 => operation(&mut stderr().lock()),
                _ => Err(Error::from_raw_os_error(9)),
            }
        }

        pub fn write(file: u32, bytes: &[u8]) -> ::std::result::Result<usize, Errno> {
            output(file, |out| out.write(bytes)).map_err(errno)
        }

        pub fn write_vectored(file: u32, buffers: &[IoSlice<'_>])
            -> ::std::result::Result<usize, Errno>
        {
            let used = &buffers[..buffers.len().min(1024)];
            output(file, |out| out.write_vectored(used)).map_err(errno)
        }

        pub fn write_all(file: u32, bytes: &[u8]) -> Result<()> {
            if bytes.is_empty() { return Ok(()); }
            output(file, |out| out.write_all(bytes))
        }

        pub struct StdoutSession(());
        pub fn stdout_session() -> StdoutSession { StdoutSession(()) }
        impl StdoutSession {
            pub fn write(&mut self, bytes: &[u8]) -> Result<usize> {
                output(1, |out| out.write(bytes))
            }
            pub fn end(self) {}
        }

        pub struct StdinSession(());
        pub fn stdin_session() -> StdinSession { StdinSession(()) }
        impl StdinSession {
            pub fn read(&mut self, dst: &mut [u8]) -> Result<usize> {
                if dst.is_empty() { return Ok(0); }
                stdin().lock().read(dst)
            }
            pub fn end(self) {}
        }
    }

    pub mod env {
        pub use ::std::env::*;
        use ::std::sync::OnceLock;

        // On Linux, OsString's encoded bytes are the original argument bytes.
        static ARGS: OnceLock<Vec<Vec<u8>>> = OnceLock::new();
        static VARS: OnceLock<Vec<Vec<u8>>> = OnceLock::new();

        pub struct Args(::std::slice::Iter<'static, Vec<u8>>);
        pub fn args() -> Args {
            Args(ARGS.get_or_init(|| args_os().map(|s| s.into_encoded_bytes()).collect()).iter())
        }
        impl Args {
            pub fn next_bytes(&mut self) -> Option<&'static [u8]> {
                self.0.next().map(Vec::as_slice)
            }
        }
        impl Iterator for Args {
            type Item = String;
            fn next(&mut self) -> Option<String> {
                self.next_bytes().map(|b| String::from_utf8(b.to_vec()).expect("non-UTF8 argument"))
            }
            fn size_hint(&self) -> (usize, Option<usize>) { self.0.size_hint() }
        }
        impl DoubleEndedIterator for Args {
            fn next_back(&mut self) -> Option<String> {
                self.0.next_back().map(|b| String::from_utf8(b.clone()).expect("non-UTF8 argument"))
            }
        }
        impl ExactSizeIterator for Args {}
        pub fn try_args() -> Result<::std::vec::IntoIter<String>, ::std::string::FromUtf8Error> {
            let words: Result<Vec<_>, _> = args().0.map(|b| String::from_utf8(b.clone())).collect();
            words.map(Vec::into_iter)
        }
        pub fn var_bytes(name: &[u8]) -> Option<&'static [u8]> {
            if name.is_empty() { return None; }
            let vars = VARS.get_or_init(|| vars_os().map(|(key, value)| {
                let mut line = key.into_encoded_bytes();
                line.push(b'=');
                line.extend(value.into_encoded_bytes());
                line
            }).collect());
            vars.iter().find_map(|line| line.strip_prefix(name)?.strip_prefix(b"="))
        }
    }

    pub mod process {
        pub use ::std::process::*;

        #[derive(Clone, Copy, Debug, Default, PartialEq)]
        pub struct ExitCode(u8);
        impl ExitCode {
            pub const SUCCESS: Self = Self(0);
            pub const FAILURE: Self = Self(1);
            pub fn to_u8(self) -> u8 { self.0 }
        }
        impl From<u8> for ExitCode {
            fn from(value: u8) -> Self { Self(value) }
        }
        impl ::std::process::Termination for ExitCode {
            fn report(self) -> ::std::process::ExitCode { self.0.into() }
        }

        pub trait Termination {
            fn report(self) -> ExitCode;
        }
        impl Termination for ExitCode {
            fn report(self) -> ExitCode { self }
        }
        impl Termination for () {
            fn report(self) -> ExitCode { ExitCode::SUCCESS }
        }
        impl<T: Termination, E: ::std::fmt::Debug> Termination for Result<T, E> {
            fn report(self) -> ExitCode {
                match self {
                    Ok(value) => value.report(),
                    Err(error) => {
                        eprintln!("Error: {error:?}");
                        ExitCode::FAILURE
                    }
                }
            }
        }
    }

    pub mod thread {
        pub use ::std::thread::*;

        fn builder(bytes: usize) -> Builder {
            let b = Builder::new();
            if bytes == 0 { b } else { b.stack_size(bytes) }
        }

        pub fn join<A: Send, B, F: FnOnce() -> A + Send, G: FnOnce() -> B>(
            first: F, second: G,
        ) -> (A, B) {
            join_with_stack(0, first, second)
        }

        pub fn join_with_stack<A: Send, B, F: FnOnce() -> A + Send, G: FnOnce() -> B>(
            bytes: usize, first: F, second: G,
        ) -> (A, B) {
            ::std::thread::scope(|scope| {
                let child = builder(bytes).spawn_scoped(scope, first).expect("spawn failed");
                let local = second();
                (child.join().expect("child panicked"), local)
            })
        }

        pub struct JoinHandle<T>(::std::thread::JoinHandle<T>);

        impl<T> JoinHandle<T> {
            pub fn join(self) -> T { self.0.join().expect("child panicked") }
        }

        pub fn spawn<T: Send + 'static, F: FnOnce() -> T + Send + 'static>(f: F) -> JoinHandle<T> {
            spawn_with_stack(0, f)
        }

        pub fn spawn_with_stack<T: Send + 'static, F: FnOnce() -> T + Send + 'static>(
            bytes: usize, f: F,
        ) -> JoinHandle<T> {
            JoinHandle(builder(bytes).spawn(f).expect("spawn failed"))
        }

        // Rust's scope adds a lifetime for the scope itself. Leave both lifetimes
        // inferred in Rattle closures. Host auto-join keeps dropped handles safe.
        pub struct Scope<'scope, 'env: 'scope>(&'scope ::std::thread::Scope<'scope, 'env>);
        pub struct ScopedJoinHandle<'scope, T>(::std::thread::ScopedJoinHandle<'scope, T>);

        pub fn scope<'env, F, T>(work: F) -> T
        where F: for<'scope> FnOnce(&Scope<'scope, 'env>) -> T {
            ::std::thread::scope(|s| work(&Scope(s)))
        }

        impl<'scope, 'env> Scope<'scope, 'env> {
            pub fn spawn<F, T>(&self, work: F) -> ScopedJoinHandle<'scope, T>
            where F: FnOnce() -> T + Send + 'scope, T: Send + 'scope {
                self.spawn_with_stack(0, work)
            }

            pub fn spawn_with_stack<F, T>(&self, bytes: usize, work: F) -> ScopedJoinHandle<'scope, T>
            where F: FnOnce() -> T + Send + 'scope, T: Send + 'scope {
                ScopedJoinHandle(builder(bytes).spawn_scoped(self.0, work).expect("spawn failed"))
            }
        }

        impl<T> ScopedJoinHandle<'_, T> {
            pub fn join(self) -> T { self.0.join().expect("child panicked") }
            pub fn is_finished(&self) -> bool { self.0.is_finished() }
        }

        pub fn spawn_endless<F: FnOnce() + Send + 'static>(f: F) {
            spawn_detached(f);
        }

        pub fn spawn_detached<F: FnOnce() + Send + 'static>(f: F) {
            drop(spawn(f));
        }

        pub fn spawn_detached_with_stack<F: FnOnce() + Send + 'static>(bytes: usize, f: F) {
            drop(spawn_with_stack(bytes, f));
        }
    }

    pub mod sync {
        pub use ::std::sync::*;
        use ::std::{marker::PhantomData, ops::{Deref, DerefMut}};

        // Numeric lock levels are ghost state. Keep their type distinction only.
        pub enum Unleveled {}
        pub enum Leveled {}
        pub struct Mutex<T, L = Unleveled>(::std::sync::Mutex<T>, PhantomData<L>);

        impl<T> Mutex<T> {
            pub const fn new(value: T) -> Self {
                Self(::std::sync::Mutex::new(value), PhantomData)
            }
        }

        impl<T> Mutex<T, Leveled> {
            pub const fn with_level(value: T) -> Self {
                Self(::std::sync::Mutex::new(value), PhantomData)
            }
        }

        impl<T, L> Mutex<T, L> {
            pub fn lock(&self) -> MutexGuard<'_, T> {
                MutexGuard(self.0.lock().expect("poisoned mutex"), &self.0)
            }
            pub fn into_inner(self) -> T { self.0.into_inner().expect("poisoned mutex") }
        }

        impl<T: Default> Default for Mutex<T> {
            fn default() -> Self { Self::new(T::default()) }
        }

        impl<T> From<T> for Mutex<T> {
            fn from(value: T) -> Self { Self::new(value) }
        }

        pub struct MutexGuard<'a, T>(::std::sync::MutexGuard<'a, T>, &'a ::std::sync::Mutex<T>);

        // Use one wait set for wait() and listen(). A listener takes a generation
        // snapshot before unlocking the user's mutex. Checking it and sleeping
        // under the same private lock prevents lost notifications.
        #[derive(Debug, Default)]
        pub struct Condvar {
            notices: ::std::sync::Mutex<u32>,
            changed: ::std::sync::Condvar,
        }

        pub struct Listener<'a> { owner: &'a Condvar, seen: u32 }

        impl Condvar {
            pub const fn new() -> Self {
                Self { notices: ::std::sync::Mutex::new(0), changed: ::std::sync::Condvar::new() }
            }

            pub fn listen(&self) -> Listener<'_> {
                Listener { owner: self, seen: *self.notices.lock().unwrap() }
            }

            pub fn wait<'a, T>(&self, guard: MutexGuard<'a, T>) -> MutexGuard<'a, T> {
                let pending = self.listen();
                let mutex = guard.1;
                guard.unlock();
                pending.wait();
                MutexGuard(mutex.lock().expect("poisoned mutex"), mutex)
            }

            pub fn wait_while<'a, T, F: FnMut(&mut T) -> bool>(
                &self, mut guard: MutexGuard<'a, T>, mut condition: F,
            ) -> MutexGuard<'a, T> {
                while condition(&mut *guard) { guard = self.wait(guard); }
                guard
            }

            fn notify(&self, all: bool) {
                let mut n = self.notices.lock().unwrap();
                *n = n.wrapping_add(1);
                if all { self.changed.notify_all(); } else { self.changed.notify_one(); }
            }

            pub fn notify_one(&self) { self.notify(false); }
            pub fn notify_all(&self) { self.notify(true); }
        }

        impl Listener<'_> {
            pub fn wait(self) {
                let current = self.owner.notices.lock().unwrap();
                if *current == self.seen {
                    drop(self.owner.changed.wait(current).unwrap());
                }
            }
        }

        impl<T> MutexGuard<'_, T> {
            pub fn unlock(self) { drop(self); }
        }

        impl<T> Deref for MutexGuard<'_, T> {
            type Target = T;
            fn deref(&self) -> &T { &self.0 }
        }

        impl<T> DerefMut for MutexGuard<'_, T> {
            fn deref_mut(&mut self) -> &mut T { &mut self.0 }
        }

        #[derive(Debug)]
        pub struct RwLock<T, L = Unleveled>(::std::sync::RwLock<T>, PhantomData<L>);

        #[derive(Debug, Clone, Copy)]
        pub enum TryLockError { WouldBlock }

        impl ::std::fmt::Display for TryLockError {
            fn fmt(&self, f: &mut ::std::fmt::Formatter<'_>) -> ::std::fmt::Result {
                f.write_str("lock acquisition would block")
            }
        }
        impl ::std::error::Error for TryLockError {}

        fn try_guard<G>(res: ::std::sync::TryLockResult<G>) -> Result<G, TryLockError> {
            match res {
                Ok(guard) => Ok(guard),
                Err(::std::sync::TryLockError::WouldBlock) => Err(TryLockError::WouldBlock),
                Err(::std::sync::TryLockError::Poisoned(_)) => panic!("poisoned rwlock"),
            }
        }

        impl<T> RwLock<T> {
            pub const fn new(value: T) -> Self {
                Self(::std::sync::RwLock::new(value), PhantomData)
            }
            pub fn try_read(&self) -> Result<RwLockReadGuard<'_, T>, TryLockError> {
                try_guard(self.0.try_read())
            }
            pub fn try_write(&self) -> Result<RwLockWriteGuard<'_, T>, TryLockError> {
                try_guard(self.0.try_write())
            }
        }

        impl<T> RwLock<T, Leveled> {
            pub const fn with_level(value: T) -> Self {
                Self(::std::sync::RwLock::new(value), PhantomData)
            }
        }

        impl<T, L> RwLock<T, L> {
            pub fn read(&self) -> RwLockReadGuard<'_, T> {
                self.0.read().expect("poisoned rwlock")
            }
            pub fn write(&self) -> RwLockWriteGuard<'_, T> {
                self.0.write().expect("poisoned rwlock")
            }
            pub fn get_mut(&mut self) -> &mut T { self.0.get_mut().expect("poisoned rwlock") }
            pub fn into_inner(self) -> T { self.0.into_inner().expect("poisoned rwlock") }
        }

        impl<T: Default> Default for RwLock<T> {
            fn default() -> Self { Self::new(T::default()) }
        }

        impl<T> From<T> for RwLock<T> {
            fn from(value: T) -> Self { Self::new(value) }
        }

        pub mod atomic {
            use ::std::sync::atomic as host;
            pub use host::Ordering;
            use Ordering::*;

            // Rattle reads acquire and writes release, even for Relaxed.
            fn read(o: Ordering) -> Ordering { if o == SeqCst { o } else { Acquire } }
            fn write(o: Ordering) -> Ordering { if o == SeqCst { o } else { Release } }
            fn modify(o: Ordering) -> Ordering { if o == SeqCst { o } else { AcqRel } }
            pub fn fence(o: Ordering) { if o == SeqCst { host::fence(o); } }
            pub fn compiler_fence(o: Ordering) { fence(o); }

            macro_rules! atomic {
                ($name:ident, $t:ty, $($op:ident),*) => {
                    #[derive(Default)]
                    pub struct $name(host::$name);
                    impl From<$t> for $name {
                        fn from(x: $t) -> Self { Self::new(x) }
                    }
                    impl $name {
                        pub const fn new(x: $t) -> Self { Self(host::$name::new(x)) }
                        pub fn into_inner(self) -> $t { self.0.into_inner() }
                        pub fn get_mut(&mut self) -> &mut $t { self.0.get_mut() }
                        pub fn load(&self, o: Ordering) -> $t { self.0.load(read(o)) }
                        pub fn store(&self, x: $t, o: Ordering) { self.0.store(x, write(o)); }
                        pub fn swap(&self, x: $t, o: Ordering) -> $t { self.0.swap(x, modify(o)) }
                        $(
                            pub fn $op(&self, x: $t, o: Ordering) -> $t {
                                self.0.$op(x, modify(o))
                            }
                        )*
                        pub fn compare_exchange(&self, old: $t, new: $t, ok: Ordering, fail: Ordering)
                            -> Result<$t, $t>
                        {
                            let success = if fail == SeqCst { SeqCst } else { modify(ok) };
                            self.0.compare_exchange(old, new, success, read(fail))
                        }
                        pub fn compare_exchange_weak(&self, old: $t, new: $t, ok: Ordering, fail: Ordering)
                            -> Result<$t, $t>
                        {
                            // Rattle's weak CAS does not spuriously fail.
                            self.compare_exchange(old, new, ok, fail)
                        }
                        pub fn fetch_update<F: FnMut($t) -> Option<$t>>(
                            &self, set: Ordering, get: Ordering, mut f: F,
                        ) -> Result<$t, $t> {
                            let mut old = self.load(get);
                            while let Some(new) = f(old) {
                                match self.compare_exchange(old, new, set, get) {
                                    Ok(value) => return Ok(value),
                                    Err(found) => old = found,
                                }
                            }
                            Err(old)
                        }
                        pub fn try_update<F: FnMut($t) -> Option<$t>>(
                            &self, set: Ordering, get: Ordering, f: F,
                        ) -> Result<$t, $t> {
                            self.fetch_update(set, get, f)
                        }
                    }
                };
            }

            macro_rules! integers {
                ($($name:ident : $t:ty),*) => {$(
                    atomic!($name, $t, fetch_add, fetch_sub, fetch_min, fetch_max,
                            fetch_and, fetch_or, fetch_xor, fetch_nand);
                )*};
            }
            integers!(AtomicU8:u8, AtomicU16:u16, AtomicU32:u32, AtomicU64:u64, AtomicUsize:usize,
                      AtomicI8:i8, AtomicI16:i16, AtomicI32:i32, AtomicI64:i64, AtomicIsize:isize);
            atomic!(AtomicBool, bool, fetch_and, fetch_or, fetch_xor, fetch_nand);
            impl AtomicBool {
                pub fn fetch_not(&self, o: Ordering) -> bool { self.fetch_xor(true, o) }
            }
        }
    }

    pub mod slot {
        use ::std::mem::ManuallyDrop;

        // The preview pays for a tag to check fullness at each access. Just as
        // in Rattle, only clear() drops a stored value. Layout is not preserved.
        pub struct Slot<T>(Option<ManuallyDrop<T>>);

        impl<T> Slot<T> {
            pub fn put(&mut self, value: T) { self.0 = Some(ManuallyDrop::new(value)); }
            pub fn get(&self) -> &T { self.0.as_ref().expect("read of empty slot") }
            pub fn get_mut(&mut self) -> &mut T { self.0.as_mut().expect("write to empty slot") }
            pub fn clear(&mut self) { drop(self.take()); }
            pub fn take(&mut self) -> T {
                ManuallyDrop::into_inner(self.0.take().expect("take from empty slot"))
            }
        }

        pub fn empty_array<T, const N: usize>() -> [Slot<T>; N] {
            ::std::array::from_fn(|_| Slot(None))
        }
        pub fn from_array<T, const N: usize>(values: [T; N]) -> [Slot<T>; N] {
            values.map(|x| Slot(Some(ManuallyDrop::new(x))))
        }
        pub fn take_array<T, const N: usize>(slots: &mut [Slot<T>; N]) -> [T; N] {
            ::std::array::from_fn(|i| slots[i].take())
        }
    }
}
