// Rattle's slice helpers distinguish bitwise copies from a user-defined Clone.
#[allow(dead_code, unused_imports)]
pub mod slice {
    pub use ::std::slice::*;
    pub fn fill_copies<T: Copy>(items: &mut [T], value: T) {
        for item in items { *item = value; }
    }
    #[cfg(rattlec_allow_unsafe)]
    pub unsafe fn copy_to_raw<T: Copy>(source: &[T], target: *mut T) {
        if !source.is_empty() {
            // Caller must supply valid disjoint storage for the whole slice.
            unsafe { ::std::ptr::copy_nonoverlapping(source.as_ptr(), target, source.len()) }
        }
    }
}

#[allow(dead_code, unused_imports)]
pub mod ptr {
    pub use ::std::ptr::*;
    // Rattle permits any pointer in a zero-length copy. Never issue a host
    // copy intrinsic in that case (the Rust primitive imposes extra validity).
    #[cfg(rattlec_allow_unsafe)]
    pub unsafe fn copy<T>(source: *const T, target: *mut T, count: usize) {
        if count != 0 { unsafe { ::std::ptr::copy(source, target, count) } }
    }
    #[cfg(rattlec_allow_unsafe)]
    pub unsafe fn copy_nonoverlapping<T>(source: *const T, target: *mut T, count: usize) {
        if count != 0 { unsafe { ::std::ptr::copy_nonoverlapping(source, target, count) } }
    }
}

// Proof-only raw memory primitives remain genuinely unsafe: the preview
// cannot establish provenance, alignment, initialization or ownership.
#[cfg(rattlec_allow_unsafe)]
#[allow(dead_code)]
pub mod operations {
    pub const unsafe fn size_of<T>() -> usize { ::std::mem::size_of::<T>() }
    pub const unsafe fn align_of<T>() -> usize { ::std::mem::align_of::<T>() }
    pub unsafe fn select<T>(condition: bool, a: T, b: T) -> T {
        if condition { ::std::mem::forget(b); a } else { ::std::mem::forget(a); b }
    }
    pub unsafe fn addr<T>(pointer: *const T) -> usize { pointer.addr() }
    pub unsafe fn with_addr<T>(pointer: *const T, address: usize) -> *mut T {
        pointer.with_addr(address).cast_mut()
    }
    pub unsafe fn load<T>(source: *const T) -> T { unsafe { source.read() } }
    pub unsafe fn store<T>(target: *mut T, value: T) { unsafe { target.write(value) } }
    pub unsafe fn load_unaligned<T>(source: *const T) -> T { unsafe { source.read_unaligned() } }
    pub unsafe fn store_unaligned<T>(target: *mut T, value: T) { unsafe { target.write_unaligned(value) } }
    pub unsafe fn copy_bytes<T>(target: *mut T, source: *const T, bytes: usize) {
        if bytes != 0 { unsafe { ::std::ptr::copy(source.cast::<u8>(), target.cast::<u8>(), bytes) } }
    }
    pub unsafe fn copy_nonoverlapping<T>(target: *mut T, source: *const T, bytes: usize) {
        if bytes != 0 { unsafe { ::std::ptr::copy_nonoverlapping(source.cast::<u8>(), target.cast::<u8>(), bytes) } }
    }
    pub unsafe fn drop_in_place<T>(target: *mut T) { unsafe { ::std::ptr::drop_in_place(target) } }
    pub unsafe fn forget<T>(value: T) { ::std::mem::forget(value) }
}
