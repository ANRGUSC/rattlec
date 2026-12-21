// Trusted-code preview adapter for the Linux x86-64 libc ABI. No proof or
// I/O-log claims. All slice lengths are checked before crossing the ABI.
#[cfg(all(rattlec_allow_unsafe, target_os = "linux", target_arch = "x86_64"))]
#[allow(dead_code)]
pub mod linux {
    use ::std::{ffi::CStr, ptr};
    use ::std::os::raw::{c_char, c_int, c_uint};
    const EINVAL: isize = -22;
    const EFAULT: isize = -14;
    mod c {
        use super::*;
        unsafe extern "C" {
            pub fn open(path: *const c_char, flags: c_int, ...) -> c_int;
            pub fn close(fd: c_int) -> c_int;
            pub fn socket(domain: c_int, kind: c_int, protocol: c_int) -> c_int;
            pub fn bind(fd: c_int, addr: *const u8, len: c_uint) -> c_int;
            pub fn connect(fd: c_int, addr: *const u8, len: c_uint) -> c_int;
            pub fn listen(fd: c_int, backlog: c_int) -> c_int;
            pub fn getsockname(fd: c_int, addr: *mut u8, len: *mut c_uint) -> c_int;
            pub fn accept(fd: c_int, addr: *mut u8, len: *mut c_uint) -> c_int;
            pub fn accept4(fd: c_int, addr: *mut u8, len: *mut c_uint, flags: c_int) -> c_int;
            pub fn sendto(fd: c_int, buf: *const u8, count: usize, flags: c_int, addr: *const u8, len: c_uint) -> isize;
            pub fn recvfrom(fd: c_int, buf: *mut u8, count: usize, flags: c_int, addr: *mut u8, len: *mut c_uint) -> isize;
            pub fn write(fd: c_int, buf: *const ::std::ffi::c_void, count: usize) -> isize;
            pub fn getsockopt(fd: c_int, level: c_int, opt: c_int, buf: *mut u8, len: *mut c_uint) -> c_int;
            pub fn setsockopt(fd: c_int, level: c_int, opt: c_int, buf: *const u8, len: c_uint) -> c_int;
            pub fn ioctl(fd: c_int, request: ::std::os::raw::c_ulong, ...) -> c_int;
            pub fn prctl(option: c_int, ...) -> c_int;
        }
    }
    // libc writes errno, whereas the Rattle API exposes negative Linux errno.
    fn result(value: isize) -> isize {
        if value == -1 { -isize::try_from(::std::io::Error::last_os_error().raw_os_error().unwrap_or(5)).unwrap_or(5) } else { value }
    }
    fn input(data: Option<&[u8]>, len: u32) -> Result<*const u8, isize> {
        match data { Some(data) if len as usize <= data.len() => Ok(data.as_ptr()), Some(_) => Err(EINVAL), None => Ok(ptr::null()) }
    }
    fn output_len(data: &[u8], bytes: &[u8]) -> Result<u32, isize> {
        let n = u32::from_ne_bytes(bytes.get(..4).ok_or(EINVAL)?.try_into().map_err(|_| EINVAL)?);
        if n as usize > data.len() { Err(EINVAL) } else { Ok(n) }
    }
    fn finish_len(value: isize, len: u32, bytes: &mut [u8]) -> isize {
        let answer = result(value);
        if answer >= 0 { bytes[..4].copy_from_slice(&len.to_ne_bytes()); }
        answer
    }
    pub fn open(path: &[u8], flags: u32, mode: u32) -> isize {
        let Ok(path) = CStr::from_bytes_until_nul(path) else { return EINVAL };
        // SAFETY: NUL termination checked. The caller owns the returned descriptor.
        result(unsafe { c::open(path.as_ptr(), flags as c_int, mode) } as isize)
    }
    /// The caller must own this descriptor and must not leave any Rust owners alive.
    pub unsafe fn close(fd: u32) -> isize { result(unsafe { c::close(fd as c_int) } as isize) }
    pub fn socket(domain: u32, kind: u32, protocol: u32) -> isize {
        // Only ordinary IP stream/datagram sockets are adapted here.
        if !matches!(domain, 2 | 10) || !matches!(kind & 0xf, 1 | 2) { return EINVAL }
        result(unsafe { c::socket(domain as c_int, kind as c_int, protocol as c_int) } as isize)
    }
    pub fn bind(fd: u32, addr: Option<&[u8]>, len: u32) -> isize {
        let addr = match input(addr, len) { Ok(p) => p, Err(e) => return e };
        result(unsafe { c::bind(fd as c_int, addr, len) } as isize)
    }
    pub fn connect(fd: u32, addr: Option<&[u8]>, len: u32) -> isize {
        let addr = match input(addr, len) { Ok(p) => p, Err(e) => return e };
        result(unsafe { c::connect(fd as c_int, addr, len) } as isize)
    }
    pub fn listen(fd: u32, backlog: u32) -> isize { result(unsafe { c::listen(fd as c_int, backlog as c_int) } as isize) }
    pub fn getsockname(fd: u32, addr: &mut [u8], size: &mut [u8]) -> isize {
        let mut len = match output_len(addr, size) { Ok(n) => n, Err(e) => return e };
        let ret = unsafe { c::getsockname(fd as c_int, addr.as_mut_ptr(), &mut len) };
        finish_len(ret as isize, len, size)
    }
    pub fn accept(fd: u32, addr: &mut [u8], size: &mut [u8]) -> isize {
        let mut len = match output_len(addr, size) { Ok(n) => n, Err(e) => return e };
        let ret = unsafe { c::accept(fd as c_int, addr.as_mut_ptr(), &mut len) };
        finish_len(ret as isize, len, size)
    }
    pub fn accept4_no_address(fd: u32, addr: usize, size: usize, flags: u32) -> isize {
        if addr != 0 || size != 0 { return EFAULT }
        result(unsafe { c::accept4(fd as c_int, ptr::null_mut(), ptr::null_mut(), flags as c_int) } as isize)
    }
    pub fn sendto(fd: u32, data: &[u8], flags: u32, addr: Option<&[u8]>, len: u32) -> isize {
        let addr = match input(addr, len) { Ok(p) => p, Err(e) => return e };
        result(unsafe { c::sendto(fd as c_int, data.as_ptr(), data.len(), flags as c_int, addr, len) })
    }
    pub fn recvfrom(fd: u32, data: &mut [u8], flags: u32, addr: &mut [u8], size: &mut [u8]) -> isize {
        let mut len = match output_len(addr, size) { Ok(n) => n, Err(e) => return e };
        let ret = unsafe { c::recvfrom(fd as c_int, data.as_mut_ptr(), data.len(), flags as c_int, addr.as_mut_ptr(), &mut len) };
        finish_len(ret, len, size)
    }
    pub fn recvfrom_no_address(fd: u32, data: &mut [u8], flags: u32, addr: usize) -> isize {
        if addr != 0 { return EFAULT }
        result(unsafe { c::recvfrom(fd as c_int, data.as_mut_ptr(), data.len(), flags as c_int, ptr::null_mut(), ptr::null_mut()) })
    }
    pub fn write(fd: u32, data: &[u8]) -> isize { result(unsafe { c::write(fd as c_int, data.as_ptr().cast(), data.len()) }) }
    fn get(fd: u32, level: u32, opt: u32, data: &mut [u8], size: &mut [u8]) -> isize {
        let mut len = match output_len(data, size) { Ok(n) => n, Err(e) => return e };
        let ret = unsafe { c::getsockopt(fd as c_int, level as c_int, opt as c_int, data.as_mut_ptr(), &mut len) };
        finish_len(ret as isize, len, size)
    }
    fn set(fd: u32, level: u32, opt: u32, data: Option<&[u8]>, len: u32) -> isize {
        let data = match input(data, len) { Ok(p) => p, Err(e) => return e };
        result(unsafe { c::setsockopt(fd as c_int, level as c_int, opt as c_int, data, len) } as isize)
    }
    macro_rules! options {
        ($(($get:ident, $set:ident, $level:expr, $option:expr)),+ $(,)?) => {$ (
            pub fn $get(fd: u32, level: u32, opt: u32, data: &mut [u8], len: &mut [u8]) -> isize {
                if level != $level || opt != $option { return EINVAL }
                get(fd, level, opt, data, len)
            }
            pub fn $set(fd: u32, level: u32, opt: u32, data: Option<&[u8]>, len: u32) -> isize {
                if level != $level || opt != $option { return EINVAL }
                set(fd, level, opt, data, len)
            }
        )+};
    }
    options!((getsockopt_reuseport, setsockopt_reuseport, 1, 15),
             (getsockopt_keepidle, setsockopt_keepidle, 6, 4),
             (getsockopt_keepintvl, setsockopt_keepintvl, 6, 5),
             (getsockopt_keepcnt, setsockopt_keepcnt, 6, 6),
             (getsockopt_ipv6_unicast_hops, setsockopt_ipv6_unicast_hops, 41, 16),
             (getsockopt_ipv6_multicast_hops, setsockopt_ipv6_multicast_hops, 41, 18),
             (getsockopt_ipv6_v6only, setsockopt_ipv6_v6only, 41, 26),
             (getsockopt_sndbuf, setsockopt_sndbuf, 1, 7),
             (getsockopt_rcvbuf, setsockopt_rcvbuf, 1, 8),
             (getsockopt_quickack, setsockopt_quickack, 6, 12),
             (getsockopt_user_timeout, setsockopt_user_timeout, 6, 18),
             (getsockopt_rto_max_ms, setsockopt_rto_max_ms, 6, 44),
             (getsockopt_rto_min_us, setsockopt_rto_min_us, 6, 45));
    pub fn getsockopt_tcp_info(fd: u32, level: u32, opt: u32, data: &mut [u8], len: &mut [u8]) -> isize {
        if level != 6 || opt != 11 { return EINVAL }
        get(fd, level, opt, data, len)
    }
    pub fn ioctl_tiocoutq(fd: u32, request: u32, bytes: &mut [u8]) -> isize {
        if request != 0x5411 || bytes.len() < 4 { return EINVAL }
        let mut count: c_int = 0;
        let ans = result(unsafe { c::ioctl(fd as c_int, request as ::std::os::raw::c_ulong, &mut count as *mut c_int) } as isize);
        if ans == 0 { bytes[..4].copy_from_slice(&count.to_ne_bytes()); }
        ans
    }
    pub fn prctl_get_name(option: u32, bytes: &mut [u8]) -> isize {
        if option != 16 || bytes.len() < 16 { return EINVAL }
        result(unsafe { c::prctl(16, bytes.as_mut_ptr(), 0usize, 0usize, 0usize) } as isize)
    }
    pub fn prctl_set_name(option: u32, bytes: &[u8]) -> isize {
        if option != 15 { return EINVAL }
        let Ok(name) = CStr::from_bytes_until_nul(bytes) else { return EINVAL };
        let mut fixed = [0u8; 16];
        let n = name.to_bytes().len().min(15);
        fixed[..n].copy_from_slice(&name.to_bytes()[..n]);
        result(unsafe { c::prctl(15, fixed.as_ptr(), 0usize, 0usize, 0usize) } as isize)
    }
    pub fn getsockopt_linger(fd: u32, level: u32, opt: u32, data: &mut [u8], len: &mut [u8]) -> isize {
        if level != 1 || opt != 13 { return EINVAL }
        get(fd, level, opt, data, len)
    }
    pub fn getsockopt_type(fd: u32, level: u32, opt: u32, data: &mut [u8], len: &mut [u8]) -> isize {
        if level != 1 || opt != 3 { return EINVAL }
        get(fd, level, opt, data, len)
    }
    pub fn setsockopt_linger(fd: u32, level: u32, opt: u32, data: &[u8], len: u32) -> isize {
        if level != 1 || opt != 13 { return EINVAL }
        set(fd, level, opt, Some(data), len)
    }
}
