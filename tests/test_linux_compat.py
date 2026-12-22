import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == 'linux' and platform.machine() == 'x86_64'
                     and shutil.which('rustc'), 'Linux x86-64 and rustc required')
class LinuxCompatibilityTests(unittest.TestCase):
    def test_opt_in_and_checked_buffers(self):
        source = r'''
use std::os::linux;
fn main() {
    // No descriptor creation, kernel read or write for invalid lengths.
    assert_eq!(linux::bind(u32::MAX, Some(&[0]), 16), -22);
    assert_eq!(linux::getsockname(u32::MAX, &mut [0], &mut [128, 0, 0, 0]), -22);
    assert_eq!(linux::getsockopt_type(u32::MAX, 1, 3, &mut [0], &mut [128, 0, 0, 0]), -22);
    assert_eq!(linux::open(b"missing_nul", 0, 0), -22);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'main.rs'
            path.write_text(source)
            base = [sys.executable, '-m', 'rattlec', 'run', str(path), '--out-dir', str(root/'build')]
            refused = subprocess.run(base, capture_output=True, timeout=60)
            self.assertNotEqual(refused.returncode, 0)
            accepted = subprocess.run(base + ['--compatibility'], capture_output=True, timeout=60)
            self.assertEqual(accepted.returncode, 0, accepted.stderr.decode(errors='replace'))

    def test_local_udp_socket(self):
        source = r'''
use std::os::linux;
fn main() {
    let a = linux::socket(2, 2, 0);
    assert!(a >= 0);
    let a = a as u32;
    assert_eq!(linux::bind(a, Some(&[2, 0, 0, 0, 127, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]), 16), 0);
    let mut address = [170; 128];
    let mut size = [128, 0, 0, 0];
    assert_eq!(linux::getsockname(a, &mut address, &mut size), 0);
    assert_eq!(size[0], 16);
    assert_eq!(address[16], 170);
    let mut value = [170; 128];
    size = [128, 0, 0, 0];
    assert_eq!(linux::getsockopt_type(a, 1, 3, &mut value, &mut size), 0);
    assert_eq!(size[0], 4);
    assert_eq!(value[0], 2);
    assert_eq!(value[4], 170);
    assert_eq!(unsafe { linux::close(a) }, 0);
}
'''
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'main.rs'
            path.write_text(source)
            cmd = [sys.executable, '-m', 'rattlec', 'run', str(path), '--out-dir', str(root/'build'), '--compatibility']
            result = subprocess.run(cmd, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
