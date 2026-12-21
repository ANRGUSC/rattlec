// Appended once per crate. Local definitions override the host's glob exports.
#[allow(dead_code, unused_imports)]
pub mod __rattlec_std {
    pub use ::std::*;

    pub mod lang {
        pub mod rust {
            // A custom by-value lookup may not borrow the stored key itself as
            // std's HashMap requires. Match the hash and the supplied equivalence
            // predicate without manufacturing a reference or relying on Eq laws.
            pub mod collections {
                pub use ::std::collections::*;
                use ::std::{borrow::Borrow, hash::{Hash, BuildHasher, RandomState}, ops::{Deref, DerefMut}};
                type Host<K,V,S> = ::std::collections::HashMap<K,V,S>;
                pub trait LooseEquivalent<K> {
                    fn equivalent(&self, key: &K) -> bool;
                }
                impl<K, Q: Eq + ?Sized> LooseEquivalent<K> for &Q where K: Borrow<Q> {
                    fn equivalent(&self, key: &K) -> bool { *self == key.borrow() }
                }

                #[derive(Clone, Debug)]
                pub struct HashMap<K,V,S = RandomState>(Host<K,V,S>);
                impl<K,V> HashMap<K,V> {
                    pub fn new() -> Self { Self(Host::new()) }
                    pub fn with_capacity(capacity: usize) -> Self { Self(Host::with_capacity(capacity)) }
                }
                impl<K,V,S> HashMap<K,V,S> {
                    pub fn with_hasher(hasher: S) -> Self { Self(Host::with_hasher(hasher)) }
                    pub fn into_native(self) -> Host<K,V,S> { self.0 }
                    pub fn from_native(map: Host<K,V,S>) -> Self { Self(map) }
                }
                impl<K: Eq + Hash,V,S: BuildHasher> HashMap<K,V,S> {
                    pub fn with_capacity_and_hasher(capacity: usize, hasher: S) -> Self {
                        Self(Host::with_capacity_and_hasher(capacity, hasher))
                    }
                    pub fn get<Q: Hash + LooseEquivalent<K>>(&self, query: Q) -> Option<&V> {
                        self.get_key_value(query).map(|(_, value)| value)
                    }
                    pub fn get_key_value<Q: Hash + LooseEquivalent<K>>(&self, query: Q) -> Option<(&K,&V)> {
                        let hash = self.0.hasher().hash_one(&query);
                        self.0.iter().find(|(key,_)| self.0.hasher().hash_one(*key) == hash && query.equivalent(key))
                    }
                    pub fn contains_key<Q: Hash + LooseEquivalent<K>>(&self, query: Q) -> bool { self.get(query).is_some() }
                }
                impl<K: Eq + Hash,V,S: BuildHasher + Clone> HashMap<K,V,S> {
                    pub fn get_mut<Q: Hash + LooseEquivalent<K>>(&mut self, query: Q) -> Option<&mut V> {
                        let seed = self.0.hasher().clone();
                        let hash = seed.hash_one(&query);
                        self.0.iter_mut().find_map(|(key, value)| {
                            (seed.hash_one(key) == hash && query.equivalent(key)).then_some(value)
                        })
                    }
                    pub fn remove<Q: Hash + LooseEquivalent<K>>(&mut self, query: Q) -> Option<V> {
                        self.remove_entry(query).map(|(_, value)| value)
                    }
                    pub fn remove_entry<Q: Hash + LooseEquivalent<K>>(&mut self, query: Q) -> Option<(K,V)> {
                        let seed = self.0.hasher().clone();
                        let hash = seed.hash_one(&query);
                        self.0.extract_if(|key,_| seed.hash_one(key) == hash && query.equivalent(key)).next()
                    }
                }
                impl<K,V,S> Deref for HashMap<K,V,S> {
                    type Target = Host<K,V,S>;
                    fn deref(&self) -> &Self::Target { &self.0 }
                }
                impl<K,V,S> DerefMut for HashMap<K,V,S> {
                    fn deref_mut(&mut self) -> &mut Self::Target { &mut self.0 }
                }
                impl<K: Eq + Hash,V, const N: usize> From<[(K,V);N]> for HashMap<K,V> {
                    fn from(values: [(K,V);N]) -> Self { Self(Host::from(values)) }
                }
                impl<K: Eq + Hash,V,S: BuildHasher + Default> FromIterator<(K,V)> for HashMap<K,V,S> {
                    fn from_iter<I: IntoIterator<Item=(K,V)>>(values: I) -> Self { Self(values.into_iter().collect()) }
                }
                impl<K,V,S> IntoIterator for HashMap<K,V,S> {
                    type Item = (K,V);
                    type IntoIter = ::std::collections::hash_map::IntoIter<K,V>;
                    fn into_iter(self) -> Self::IntoIter { self.0.into_iter() }
                }
                impl<'a,K,V,S> IntoIterator for &'a HashMap<K,V,S> {
                    type Item = (&'a K,&'a V);
                    type IntoIter = ::std::collections::hash_map::Iter<'a,K,V>;
                    fn into_iter(self) -> Self::IntoIter { self.0.iter() }
                }
                impl<'a,K,V,S> IntoIterator for &'a mut HashMap<K,V,S> {
                    type Item = (&'a K,&'a mut V);
                    type IntoIter = ::std::collections::hash_map::IterMut<'a,K,V>;
                    fn into_iter(self) -> Self::IntoIter { self.0.iter_mut() }
                }
                impl<K,V,S: Default> Default for HashMap<K,V,S> {
                    fn default() -> Self { Self(Host::default()) }
                }
                impl<K: Eq + Hash,V: PartialEq,S: BuildHasher> PartialEq for HashMap<K,V,S> {
                    fn eq(&self, other: &Self) -> bool { self.0 == other.0 }
                }
                impl<K: Eq + Hash,V: Eq,S: BuildHasher> Eq for HashMap<K,V,S> {}
            }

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
        pub use super::vec::{ZeroedVec, ExtendZeroed, FallibleVec};
        pub use super::string::FallibleString;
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

    pub mod alloc {
        pub use ::std::alloc::*;
        // Host allocator, without Rattle's kept-block reuse or heap accounting.
        pub use ::std::alloc::System as Heap;
        #[derive(Clone, Copy, Debug, Eq, PartialEq)]
        pub struct AllocError;
        impl From<::std::collections::TryReserveError> for AllocError {
            fn from(_: ::std::collections::TryReserveError) -> Self { Self }
        }
        impl ::std::fmt::Display for AllocError {
            fn fmt(&self, f: &mut ::std::fmt::Formatter<'_>) -> ::std::fmt::Result {
                f.write_str("allocation failed")
            }
        }
        impl ::std::error::Error for AllocError {}
    }

    pub mod clone {
        pub use ::std::clone::*;
        // Proof marker: preview cannot establish the exact-clone law.
        // No unsafe operation or optimization relies on this marker.
        pub trait ExactClone {}
        impl<T: ?Sized> ExactClone for T {}
    }

    pub mod string {
        pub use ::std::string::*;
        use super::alloc::AllocError;
        pub trait FallibleString {
            fn try_push(&mut self, ch: char) -> Result<(), AllocError>;
            fn try_push_str(&mut self, text: &str) -> Result<(), AllocError>;
        }
        impl FallibleString for String {
            fn try_push(&mut self, ch: char) -> Result<(), AllocError> {
                self.try_reserve(ch.len_utf8())?;
                self.push(ch);
                Ok(())
            }
            fn try_push_str(&mut self, text: &str) -> Result<(), AllocError> {
                self.try_reserve(text.len())?;
                self.push_str(text);
                Ok(())
            }
        }
    }

    pub mod vec {
        pub use ::std::vec::*;

        use super::alloc::AllocError;

        pub trait FallibleVec<T> {
            fn try_push(&mut self, value: T) -> Result<(), T>;
            fn try_insert(&mut self, index: usize, value: T) -> Result<(), T>;
            fn try_extend_from_copies(&mut self, values: &[T]) -> Result<(), AllocError> where T: Copy;
            fn try_extend_from_slice(&mut self, values: &[T]) -> Result<(), AllocError> where T: Clone;
            fn try_resize(&mut self, len: usize, value: T) -> Result<(), AllocError> where T: Clone;
        }
        impl<T> FallibleVec<T> for Vec<T> {
            fn try_push(&mut self, value: T) -> Result<(), T> {
                if self.try_reserve(1).is_err() { return Err(value); }
                self.push(value);
                Ok(())
            }
            fn try_insert(&mut self, index: usize, value: T) -> Result<(), T> {
                assert!(index <= self.len(), "index out of bounds");
                if self.try_reserve(1).is_err() { return Err(value); }
                self.insert(index, value);
                Ok(())
            }
            fn try_extend_from_copies(&mut self, values: &[T]) -> Result<(), AllocError> where T: Copy {
                self.try_reserve(values.len())?;
                self.extend_from_slice(values);
                Ok(())
            }
            fn try_extend_from_slice(&mut self, values: &[T]) -> Result<(), AllocError> where T: Clone {
                self.try_reserve(values.len())?;
                self.extend_from_slice(values);
                Ok(())
            }
            fn try_resize(&mut self, len: usize, value: T) -> Result<(), AllocError> where T: Clone {
                self.try_reserve(len.saturating_sub(self.len()))?;
                self.resize(len, value);
                Ok(())
            }
        }

        pub trait Zeroable: Sized {
            fn zeroed() -> Self;
            fn zeroed_vec(len: usize) -> Vec<Self>;
        }
        macro_rules! zeroable {
            ($($ty:ty => $zero:expr),*) => {$(
                impl Zeroable for $ty {
                    fn zeroed() -> Self { $zero }
                    fn zeroed_vec(len: usize) -> Vec<Self> { vec![$zero; len] }
                }
            )*};
        }
        zeroable!(bool => false, u8 => 0, u16 => 0, u32 => 0, u64 => 0,
            u128 => 0, usize => 0, i8 => 0, i16 => 0, i32 => 0,
            i64 => 0, i128 => 0, isize => 0, f32 => 0.0, f64 => 0.0);

        pub trait ZeroedVec: Sized {
            fn zeroed(len: usize) -> Self;
        }
        impl<T: Zeroable> ZeroedVec for Vec<T> {
            fn zeroed(len: usize) -> Self { T::zeroed_vec(len) }
        }

        pub trait ExtendZeroed {
            fn extend_zeroed(&mut self, additional: usize);
        }
        impl<T: Zeroable + Copy> ExtendZeroed for Vec<T> {
            fn extend_zeroed(&mut self, additional: usize) {
                let len = self.len();
                let total = len.checked_add(additional).expect("capacity overflow");
                if total <= self.capacity() || additional < len {
                    self.resize(total, T::zeroed());
                } else {
                    // Match Rattle's allocation path without its kept-block
                    // optimization, safely handling a wrong Zeroable impl.
                    let mut longer = T::zeroed_vec(total);
                    let count = len.min(longer.len());
                    longer[..count].copy_from_slice(&self[..count]);
                    *self = longer;
                }
            }
        }
    }

    pub mod num {
        pub use ::std::num::*;
        // Its values and operations have the host IEEE representation. Unlike
        // Rattle, the preview does not canonicalize arbitrary NaN payloads.
        pub type MaybeNan<F> = F;
        pub const fn maybe_nan<F>(value: F) -> F { value }
        pub mod casts {
            pub trait FloatCast<To> { fn cast(self) -> To; }
            macro_rules! casts {
                ($from:ty => $($to:ty),*) => {$(
                    impl FloatCast<$to> for $from {
                        fn cast(self) -> $to { self as $to }
                    }
                )*};
            }
            macro_rules! float_from {
                ($($from:ty),*) => {$(casts!($from => f32, f64);)*};
            }
            float_from!(u8, u16, u32, u64, u128, usize, i8, i16, i32, i64, i128, isize);
            casts!(f32 => f32, f64, u8, u16, u32, u64, u128, usize, i8, i16, i32, i64, i128, isize);
            casts!(f64 => f32, f64, u8, u16, u32, u64, u128, usize, i8, i16, i32, i64, i128, isize);
        }
    }

    pub mod hash {
        pub use ::std::hash::*;

        // Rattle's pinned wyhash-derived folded hasher, specified by
        // library/third_party/wyhash/core/src/hash/fold.rt (3237c149).
        // This independent implementation is not suitable for adversarial keys.
        #[derive(Clone, Copy, Debug)]
        pub struct FoldHasher(u64);
        impl Default for FoldHasher {
            fn default() -> Self { Self(0x243f6a8885a308d3) }
        }
        const FACTOR: u64 = 0x9e3779b97f4a7c15;
        fn fold(one: u64, two: u64) -> u64 {
            let product = u128::from(one) * u128::from(two);
            ((product >> 64) ^ product) as u64
        }
        fn little(bytes: &[u8]) -> u64 {
            bytes.iter().rev().fold(0, |acc, byte| (acc << 8) | u64::from(*byte))
        }
        impl FoldHasher {
            fn short(&mut self, data: u64, count: u64) {
                self.0 = fold(data ^ self.0, FACTOR ^ (count << 1));
            }
            fn long(&mut self, left: u64, right: u64) {
                self.0 = fold(left ^ self.0.wrapping_add(16), right ^ FACTOR);
            }
        }
        impl Hasher for FoldHasher {
            fn finish(&self) -> u64 { self.0 }
            fn write(&mut self, bytes: &[u8]) {
                match bytes.len() {
                    0 => self.short(0, 0),
                    n @ 1..=3 => {
                        let first = u64::from(bytes[0]);
                        let middle = u64::from(bytes[n / 2]);
                        let last = u64::from(bytes[n - 1]);
                        self.short(first | middle << 8 | last << 16, n as u64);
                    }
                    n @ 4..=8 => self.short(little(&bytes[..4]) |
                        little(&bytes[n - 4..]) << ((n - 4) * 8), n as u64),
                    n => {
                        let mut acc = self.0.wrapping_add(n as u64);
                        let mut remaining = bytes;
                        while remaining.len() > 16 {
                            acc = fold(little(&remaining[..8]) ^ acc,
                                little(&remaining[8..16]) ^ FACTOR);
                            remaining = &remaining[16..];
                        }
                        // For a partial final block, overlap half-words with
                        // the preceding whole block exactly as the algorithm defines.
                        acc = fold(little(&bytes[n.saturating_sub(16)..n.max(16) - 8]) ^ acc,
                            little(&bytes[n-8..]) ^ FACTOR);
                        self.0 = acc;
                    }
                }
            }
            fn write_u8(&mut self, value: u8) { self.short(u64::from(value) * 0x10101, 1); }
            fn write_u16(&mut self, value: u16) {
                let word = u64::from(value);
                self.short(word | (word >> 8) << 16, 2);
            }
            fn write_u32(&mut self, value: u32) { self.short(u64::from(value), 4); }
            fn write_u64(&mut self, value: u64) { self.short(value, 8); }
            fn write_u128(&mut self, value: u128) { self.long(value as u64, (value >> 64) as u64); }
            fn write_usize(&mut self, value: usize) { self.write_u64(value as u64); }
            fn write_i8(&mut self, value: i8) { self.write_u8(value as u8); }
            fn write_i16(&mut self, value: i16) { self.write_u16(value as u16); }
            fn write_i32(&mut self, value: i32) { self.write_u32(value as u32); }
            fn write_i64(&mut self, value: i64) { self.write_u64(value as u64); }
            fn write_i128(&mut self, value: i128) { self.write_u128(value as u128); }
            fn write_isize(&mut self, value: isize) { self.write_usize(value as usize); }
        }

        pub fn hash_one<T: Hash>(value: &T) -> u64 {
            let mut hasher = FoldHasher::default();
            value.hash(&mut hasher);
            hasher.finish()
        }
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

    // Safe host streams only. Duplicate only the standard stream descriptors;
    // never borrow an arbitrary descriptor supplied by preview code. Buffered
    // Rust streams are not a syscall log.
    pub mod io {
        pub use ::std::io::*;

        #[derive(Clone, Copy, Debug, PartialEq, Eq)]
        pub struct Errno(pub u16);

        impl From<Errno> for Error {
            fn from(error: Errno) -> Error { Error::from_raw_os_error(i32::from(error.0)) }
        }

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

        // Duplicate a standard stream via AsFd, not from a raw integer. The
        // resulting File shares the original open-file description on Linux.
        fn standard_file(file: u32) -> ::std::result::Result<::std::fs::File, Errno> {
            use ::std::os::fd::AsFd;
            let owned = match file {
                0 => stdin().as_fd().try_clone_to_owned(),
                1 => { stdout().lock().flush().map_err(errno)?; stdout().as_fd().try_clone_to_owned() }
                2 => stderr().as_fd().try_clone_to_owned(),
                _ => return Err(Errno(9)),
            };
            owned.map(::std::fs::File::from).map_err(errno)
        }

        // One positional host operation, preserving the stream's cursor.
        // Bound by Linux's IOV_MAX and MAX_RW_COUNT; the temporary vector
        // avoids repeated positional calls and does not alias user buffers.
        const MAX_RW_COUNT: usize = 0x7ffff000;
        pub fn read_vectored_at(file: u32, buffers: &mut [IoSliceMut<'_>], offset: usize)
            -> ::std::result::Result<usize, Errno>
        {
            use ::std::os::unix::fs::FileExt;
            let host = standard_file(file)?;
            let total = buffers.iter().take(1024).fold(0usize,
                |count, b| count.saturating_add(b.len())).min(MAX_RW_COUNT);
            let mut bytes = Vec::new();
            bytes.try_reserve_exact(total).map_err(|_| Errno(12))?;
            bytes.resize(total, 0);
            let n = host.read_at(&mut bytes, offset as u64).map_err(errno)?;
            let mut used = 0;
            for buffer in buffers.iter_mut().take(1024) {
                let part = buffer.len().min(n - used);
                buffer[..part].copy_from_slice(&bytes[used..used+part]);
                used += part;
            }
            Ok(n)
        }

        pub fn write_vectored_at(file: u32, buffers: &[IoSlice<'_>], offset: usize)
            -> ::std::result::Result<usize, Errno>
        {
            use ::std::os::unix::fs::FileExt;
            let host = standard_file(file)?;
            let total = buffers.iter().take(1024).fold(0usize,
                |count, b| count.saturating_add(b.len())).min(MAX_RW_COUNT);
            let mut bytes = Vec::new();
            bytes.try_reserve_exact(total).map_err(|_| Errno(12))?;
            for buffer in buffers.iter().take(1024) {
                let part = buffer.len().min(total - bytes.len());
                bytes.extend_from_slice(&buffer[..part]);
            }
            host.write_at(&bytes, offset as u64).map_err(errno)
        }

        pub fn read_vectored_with(file: u32, buffers: &mut [IoSliceMut<'_>], offset: usize, flags: u32)
            -> ::std::result::Result<usize, Errno>
        {
            // The host safe API does not expose per-operation Linux flags.
            if flags != 0 { return Err(Errno(95)); }
            if offset == usize::MAX { read_vectored(file, buffers) }
            else { read_vectored_at(file, buffers, offset) }
        }

        pub fn write_vectored_with(file: u32, buffers: &[IoSlice<'_>], offset: usize, flags: u32)
            -> ::std::result::Result<usize, Errno>
        {
            const DSYNC: u32 = 2;
            const SYNC: u32 = 4;
            const APPEND: u32 = 16;
            if flags & !(DSYNC | SYNC | APPEND) != 0 { return Err(Errno(95)); }
            let n = if flags & APPEND != 0 {
                // A separate append-only description yields an atomic append
                // without moving the standard stream's position. Restricted to
                // regular stdout/stderr files and an explicit positional offset.
                if !matches!(file, 1 | 2) || offset == usize::MAX { return Err(Errno(95)); }
                if !standard_file(file)?.metadata().map_err(errno)?.is_file() { return Err(Errno(95)); }
                let mut append = ::std::fs::OpenOptions::new().append(true)
                    .open(format!("/proc/self/fd/{file}")).map_err(errno)?;
                append.write_vectored(&buffers[..buffers.len().min(1024)]).map_err(errno)?
            } else if offset == usize::MAX { write_vectored(file, buffers)? }
            else { write_vectored_at(file, buffers, offset)? };
            if flags != 0 {
                let host = standard_file(file)?;
                if flags & SYNC != 0 { host.sync_all().map_err(errno)?; }
                else { host.sync_data().map_err(errno)?; }
            }
            Ok(n)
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

        impl Write for StdoutSession {
            fn write(&mut self, bytes: &[u8]) -> Result<usize> { StdoutSession::write(self, bytes) }
            fn flush(&mut self) -> Result<()> { stdout().lock().flush() }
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
        impl Read for StdinSession {
            fn read(&mut self, bytes: &mut [u8]) -> Result<usize> { StdinSession::read(self, bytes) }
        }
    }

    // File operations run on the host filesystem, not on a proof-level IO log.
    pub mod fs {
        pub use ::std::fs::*;
        use ::std::{io::{self, Read, Write, Seek, SeekFrom}, path::Path};
        use ::std::os::unix::{fs::{FileExt, OpenOptionsExt}, io::{AsFd, AsRawFd, BorrowedFd, RawFd}};

        #[derive(Debug)]
        pub struct File {
            host: ::std::fs::File,
            // A safe host directory iterator is retained across directory reads.
            entries: Option<DirectoryEntries>,
        }

        #[derive(Debug)]
        struct DirectoryEntries {
            directory: ::std::fs::ReadDir,
            dots: u8,
            pending: Option<(Vec<u8>, u64, u8)>,
        }

        impl File {
            fn from_host(host: ::std::fs::File) -> Self { Self { host, entries: None } }
            pub fn open<P: AsRef<Path>>(path: P) -> io::Result<Self> {
                ::std::fs::File::open(path).map(Self::from_host)
            }
            pub fn create<P: AsRef<Path>>(path: P) -> io::Result<Self> {
                ::std::fs::File::create(path).map(Self::from_host)
            }
            pub fn create_new<P: AsRef<Path>>(path: P) -> io::Result<Self> {
                OpenOptions::new().read(true).write(true).create_new(true).open(path)
            }
            pub fn options() -> OpenOptions { OpenOptions::new() }
            pub fn metadata(&self) -> io::Result<Metadata> { self.host.metadata() }
            pub fn metadata_of<P: AsRef<Path>>(path: P) -> io::Result<Metadata> { metadata(path) }
            pub fn create_dir<P: AsRef<Path>>(path: P) -> io::Result<()> { create_dir(path) }
            pub fn remove_dir<P: AsRef<Path>>(path: P) -> io::Result<()> { remove_dir(path) }
            pub fn remove<P: AsRef<Path>>(path: P) -> io::Result<()> { remove_file(path) }
            pub fn rename<P: AsRef<Path>, Q: AsRef<Path>>(from: P, to: Q) -> io::Result<()> { rename(from, to) }
            pub fn sync_all(&self) -> io::Result<()> { self.host.sync_all() }
            pub fn sync_data(&self) -> io::Result<()> { self.host.sync_data() }
            pub fn set_len(&self, size: u64) -> io::Result<()> { self.host.set_len(size) }
            pub fn try_clone(&self) -> io::Result<File> { self.host.try_clone().map(Self::from_host) }
            // Safe std's owned File closes on drop but does not expose close(2)
            // errors. The preview cannot report those rare errors.
            pub fn close(self) -> io::Result<usize> { drop(self); Ok(0) }
        }

        impl AsFd for File { fn as_fd(&self) -> BorrowedFd<'_> { self.host.as_fd() } }
        impl AsRawFd for File { fn as_raw_fd(&self) -> RawFd { self.host.as_raw_fd() } }
        impl Read for File {
            fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.host.read(bytes) }
            fn read_vectored(&mut self, bytes: &mut [io::IoSliceMut<'_>]) -> io::Result<usize> { self.host.read_vectored(bytes) }
        }
        impl Write for File {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.host.write(bytes) }
            fn write_vectored(&mut self, bytes: &[io::IoSlice<'_>]) -> io::Result<usize> { self.host.write_vectored(bytes) }
            fn flush(&mut self) -> io::Result<()> { self.host.flush() }
        }
        impl Seek for File {
            fn seek(&mut self, position: SeekFrom) -> io::Result<u64> { self.host.seek(position) }
        }
        // Rust and Rattle allow a shared reference to operate on a file's
        // open-file description. Preserve that host capability through the wrapper.
        impl Read for &File {
            fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { (&self.host).read(bytes) }
            fn read_vectored(&mut self, bytes: &mut [io::IoSliceMut<'_>]) -> io::Result<usize> { (&self.host).read_vectored(bytes) }
        }
        impl Write for &File {
            fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { (&self.host).write(bytes) }
            fn write_vectored(&mut self, bytes: &[io::IoSlice<'_>]) -> io::Result<usize> { (&self.host).write_vectored(bytes) }
            fn flush(&mut self) -> io::Result<()> { (&self.host).flush() }
        }
        impl Seek for &File {
            fn seek(&mut self, position: SeekFrom) -> io::Result<u64> { (&self.host).seek(position) }
        }
        impl FileExt for File {
            fn read_at(&self, bytes: &mut [u8], offset: u64) -> io::Result<usize> {
                self.host.read_at(bytes, offset)
            }
            fn write_at(&self, bytes: &[u8], offset: u64) -> io::Result<usize> {
                self.host.write_at(bytes, offset)
            }
        }

        #[derive(Clone, Debug)]
        pub struct OpenOptions {
            host: ::std::fs::OpenOptions,
            flags: i32,
        }
        impl OpenOptions {
            pub fn new() -> Self { Self { host: ::std::fs::OpenOptions::new(), flags: 0 } }
            pub fn read(&mut self, value: bool) -> &mut Self { self.host.read(value); self }
            pub fn write(&mut self, value: bool) -> &mut Self { self.host.write(value); self }
            pub fn append(&mut self, value: bool) -> &mut Self { self.host.append(value); self }
            pub fn truncate(&mut self, value: bool) -> &mut Self { self.host.truncate(value); self }
            pub fn create(&mut self, value: bool) -> &mut Self { self.host.create(value); self }
            pub fn create_new(&mut self, value: bool) -> &mut Self { self.host.create_new(value); self }
            pub fn open<P: AsRef<Path>>(&self, path: P) -> io::Result<File> {
                // Rattle's file model explicitly excludes asynchronous
                // signals and direct I/O, even if the kernel accepts them.
                if self.flags & (0o20000 | 0o40000) != 0 {
                    return Err(io::Error::new(io::ErrorKind::InvalidInput,
                        "asynchronous signals and direct access aren't supported"));
                }
                self.host.open(path).map(File::from_host)
            }
        }
        impl OpenOptionsExt for OpenOptions {
            fn mode(&mut self, mode: u32) -> &mut Self { self.host.mode(mode); self }
            fn custom_flags(&mut self, flags: i32) -> &mut Self {
                self.host.custom_flags(flags); self.flags = flags; self
            }
        }

        pub mod logged {
            use super::{File, Metadata, DirectoryEntries};
            use ::std::{io::{self, Read, Write, Seek, SeekFrom}, os::unix::{ffi::OsStrExt, fs::{FileExt, DirEntryExt, MetadataExt, FileTypeExt}, io::AsRawFd}};

            pub trait Logged {
                fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize>;
                fn write(&mut self, bytes: &[u8]) -> io::Result<usize>;
                fn metadata(&mut self) -> io::Result<Metadata>;
                fn sync_all(&mut self) -> io::Result<()>;
                fn sync_data(&mut self) -> io::Result<()>;
                fn set_len(&mut self, size: usize) -> io::Result<()>;
                fn seek_to(&mut self, offset: usize) -> io::Result<usize>;
                fn seek_to_end(&mut self) -> io::Result<usize>;
                fn position(&mut self) -> io::Result<usize>;
                fn read_at(&mut self, bytes: &mut [u8], offset: usize) -> io::Result<usize>;
                fn write_at(&mut self, bytes: &[u8], offset: usize) -> io::Result<usize>;
                fn read_entries(&mut self, buffer: &mut [u8]) -> io::Result<usize>;
            }

            impl Logged for File {
                fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { Read::read(self, bytes) }
                fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { Write::write(self, bytes) }
                fn metadata(&mut self) -> io::Result<Metadata> { File::metadata(self) }
                fn sync_all(&mut self) -> io::Result<()> { File::sync_all(self) }
                fn sync_data(&mut self) -> io::Result<()> { File::sync_data(self) }
                fn set_len(&mut self, size: usize) -> io::Result<()> { self.host.set_len(size as u64) }
                fn seek_to(&mut self, offset: usize) -> io::Result<usize> {
                    self.host.seek(SeekFrom::Start(offset as u64)).map(|n| n as usize)
                }
                fn seek_to_end(&mut self) -> io::Result<usize> {
                    self.host.seek(SeekFrom::End(0)).map(|n| n as usize)
                }
                fn position(&mut self) -> io::Result<usize> {
                    self.host.stream_position().map(|n| n as usize)
                }
                fn read_at(&mut self, bytes: &mut [u8], offset: usize) -> io::Result<usize> {
                    self.host.read_at(bytes, offset as u64)
                }
                fn write_at(&mut self, bytes: &[u8], offset: usize) -> io::Result<usize> {
                    self.host.write_at(bytes, offset as u64)
                }
                fn read_entries(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
                    // Linux's /proc path refers to the open directory, including
                    // when it has been renamed. This uses a safe ReadDir rather
                    // than accepting a raw descriptor from preview code.
                    let path = format!("/proc/self/fd/{}", self.as_raw_fd());
                    if self.entries.is_none() {
                        self.entries = Some(DirectoryEntries {
                            directory: ::std::fs::read_dir(&path)?, dots: 0, pending: None,
                        });
                    }
                    let state = self.entries.as_mut().unwrap();
                    let mut used = 0;
                    loop {
                        if state.pending.is_none() {
                            let entry = if state.dots < 2 {
                                let name = if state.dots == 0 { "." } else { ".." };
                                let inode = ::std::fs::metadata(format!("{path}/{name}"))?.ino();
                                state.dots += 1;
                                (name.as_bytes().to_vec(), inode, 4)
                            } else {
                                let Some(entry) = state.directory.next() else { break };
                                let entry = entry?;
                                let kind = entry.file_type()?;
                                let mode = if kind.is_dir() { 4 } else if kind.is_file() { 8 }
                                    else if kind.is_symlink() { 10 } else if kind.is_fifo() { 1 }
                                    else if kind.is_char_device() { 2 } else if kind.is_block_device() { 6 }
                                    else if kind.is_socket() { 12 } else { 0 };
                                (entry.file_name().as_bytes().to_vec(), entry.ino(), mode)
                            };
                            state.pending = Some(entry);
                        }
                        let (name, inode, kind) = state.pending.as_ref().unwrap();
                        // Encode the actual name, inode and kind in linux_dirent64
                        // layout, with synthetic offsets (not seekable cookies).
                        let size = (20 + name.len() + 7) & !7;
                        if size > buffer.len() - used {
                            if used == 0 { return Err(io::Error::from_raw_os_error(22)); }
                            break;
                        }
                        let record = &mut buffer[used..used + size];
                        record.fill(0);
                        record[..8].copy_from_slice(&inode.to_le_bytes());
                        record[16..18].copy_from_slice(&(size as u16).to_le_bytes());
                        record[18] = *kind;
                        record[19..19 + name.len()].copy_from_slice(name);
                        used += size;
                        state.pending.take();
                    }
                    Ok(used)
                }
            }

            pub struct Names<'a>(&'a [u8]);
            impl<'a> Names<'a> {
                pub fn new(entries: &'a [u8]) -> Self { Self(entries) }
            }
            impl<'a> Iterator for Names<'a> {
                type Item = &'a [u8];
                fn next(&mut self) -> Option<Self::Item> {
                    let size = u16::from_le_bytes(self.0.get(16..18)?.try_into().ok()?) as usize;
                    let bytes = self.0.get(19..size)?;
                    let end = bytes.iter().position(|b| *b == 0)?;
                    self.0 = self.0.get(size..)?;
                    Some(&bytes[..end])
                }
            }

            // Claim/permit checks are proof-only; these wrappers transport the
            // real underlying stream, without promising log conformance.
            pub struct Stream<P>(P);
            impl<P> Stream<P> {
                pub fn new(inner: P) -> Self { Self(inner) }
                pub fn into_inner(self) -> P { self.0 }
            }
            pub type Reader = Stream<File>;
            pub type Writer = Stream<File>;
            pub type Scanner = Stream<crate::__rattlec_std::io::StdinSession>;
            pub type Printer = Stream<crate::__rattlec_std::io::StdoutSession>;
            impl<P: Read> Read for Stream<P> {
                fn read(&mut self, bytes: &mut [u8]) -> io::Result<usize> { self.0.read(bytes) }
            }
            impl<P: Write> Write for Stream<P> {
                fn write(&mut self, bytes: &[u8]) -> io::Result<usize> { self.0.write(bytes) }
                fn flush(&mut self) -> io::Result<()> { self.0.flush() }
            }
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

        fn builder(bytes: usize) -> ::std::thread::Builder {
            let b = ::std::thread::Builder::new();
            if bytes == 0 { b } else { b.stack_size(bytes) }
        }

        /// As in Rattle, a refusal is returned rather than panicking, and the
        /// returned handle joins directly to T. Thread names are proof-neutral
        /// in the Rattle API; its Builder::name is explicitly ignored.
        #[derive(Default)]
        pub struct Builder { stack_size: usize }
        impl Builder {
            pub fn new() -> Self { Self::default() }
            pub fn name(self, _name: String) -> Self { self }
            pub fn stack_size(self, stack_size: usize) -> Self { Self { stack_size } }
            pub fn spawn<T: Send + 'static, F: FnOnce() -> T + Send + 'static>(self, work: F)
                -> ::std::io::Result<JoinHandle<T>>
            {
                builder(self.stack_size).spawn(work).map(JoinHandle)
                    .map_err(|_| ::std::io::Error::from_raw_os_error(11))
            }
            pub fn spawn_scoped<'scope, 'env, T, F>(self, scope: &Scope<'scope, 'env>, work: F)
                -> ::std::io::Result<ScopedJoinHandle<'scope, T>>
            where F: FnOnce() -> T + Send + 'scope, T: Send + 'scope {
                builder(self.stack_size).spawn_scoped(scope.0, work).map(ScopedJoinHandle)
                    .map_err(|_| ::std::io::Error::from_raw_os_error(11))
            }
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

        pub mod promise {
            use super::{Condvar, Mutex, Leveled, MutexGuard};
            use ::std::{marker::PhantomData, sync::Arc};

            #[derive(Default)]
            struct Notice {
                kept: ::std::sync::Mutex<bool>,
                wake: ::std::sync::Condvar,
            }

            pub struct Brand<B>(PhantomData<fn(B) -> B>);
            impl<B> Brand<B> { pub fn with_level(self) -> Self { self } }
            pub trait Branded<R> { fn run<B: 'static>(self, brand: Brand<B>) -> R; }
            pub fn with_brand<R, W: Branded<R>>(work: W) -> R {
                work.run::<()>(Brand(PhantomData))
            }

            pub struct Promise<'a, B>(Arc<Notice>, PhantomData<(&'a mut Condvar, fn(B) -> B)>);
            pub struct Waiter<'a, B>(Arc<Notice>, PhantomData<(&'a mut Condvar, fn(B) -> B)>);
            pub struct Flag<B>(Arc<Notice>, bool, PhantomData<fn(B) -> B>);

            impl Condvar {
                pub fn promise<'a, B>(&'a mut self, _brand: Brand<B>) -> (Promise<'a, B>, Waiter<'a, B>, Flag<B>) {
                    let notice = Arc::new(Notice::default());
                    (Promise(notice.clone(), PhantomData), Waiter(notice.clone(), PhantomData),
                        Flag(notice, false, PhantomData))
                }
            }
            impl<B> Promise<'_, B> {
                pub fn notify_all(self, flag: &mut Flag<B>) {
                    assert!(Arc::ptr_eq(&self.0, &flag.0), "promise flag does not belong to this notice");
                    flag.1 = true;
                    *self.0.kept.lock().unwrap() = true;
                    self.0.wake.notify_all();
                }
            }
            impl<B: 'static> Promise<'static, B> {
                pub fn spawn<F: FnOnce(Self) + Send + 'static>(self, work: F) {
                    super::super::thread::spawn_detached(move || work(self));
                }
            }
            impl<B> Waiter<'_, B> {
                pub fn split(self) -> (Self, Self) {
                    let other = Self(self.0.clone(), PhantomData);
                    (self, other)
                }
                pub fn finds_set(&mut self, flag: &mut Flag<B>) -> bool {
                    assert!(Arc::ptr_eq(&self.0, &flag.0), "promise flag does not belong to this notice");
                    flag.1
                }
                pub fn sleep(&mut self) {
                    let kept = self.0.kept.lock().unwrap();
                    drop(self.0.wake.wait_while(kept, |kept| !*kept).unwrap());
                }
                pub fn wait<'m, T>(&mut self, mutex: &'m Mutex<T, Leveled>, guard: MutexGuard<'m, T>)
                    -> MutexGuard<'m, T>
                {
                    guard.unlock();
                    self.sleep();
                    mutex.lock()
                }
            }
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

        pub struct Slots<T>(Vec<Slot<T>>);
        impl<T> Slots<T> {
            pub const fn new() -> Self { Self(Vec::new()) }
            pub fn with_capacity(capacity: usize) -> Self {
                Self((0..capacity).map(|_| Slot(None)).collect())
            }
            pub fn try_with_capacity(capacity: usize) -> Result<Self, ::std::collections::TryReserveError> {
                let mut slots = Vec::new();
                slots.try_reserve_exact(capacity)?;
                slots.resize_with(capacity, || Slot(None));
                Ok(Self(slots))
            }
            pub fn try_grow(&mut self, capacity: usize) -> Result<(), ::std::collections::TryReserveError> {
                assert!(capacity >= self.capacity());
                self.0.try_reserve_exact(capacity - self.capacity())?;
                self.0.resize_with(capacity, || Slot(None));
                Ok(())
            }
            pub fn capacity(&self) -> usize { self.0.len() }
            pub fn as_slice(&self) -> &[Slot<T>] { &self.0 }
            pub fn as_mut_slice(&mut self) -> &mut [Slot<T>] { &mut self.0 }
            pub fn put(&mut self, index: usize, value: T) { self.0[index].put(value); }
            pub fn take(&mut self, index: usize) -> T { self.0[index].take() }
            pub fn at(&self, index: usize) -> &T { self.0[index].get() }
            pub fn at_mut(&mut self, index: usize) -> &mut T { self.0[index].get_mut() }
            pub fn vacated(mut self) -> Self {
                for slot in &mut self.0 { slot.0 = None; }
                self
            }
            pub fn from_vec(values: Vec<T>) -> Self {
                let capacity = values.capacity();
                let mut slots = Self::with_capacity(capacity);
                for (slot, value) in slots.0.iter_mut().zip(values) { slot.put(value); }
                slots
            }
            pub fn into_vec(mut self, len: usize) -> Vec<T> {
                assert!(len <= self.capacity());
                let mut values = Vec::with_capacity(self.capacity());
                for slot in &mut self.0[..len] { values.push(slot.take()); }
                values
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
