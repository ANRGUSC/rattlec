import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(shutil.which('rustc'), 'rustc required')
class MemoryCompatibilityTests(unittest.TestCase):
    def run_source(self, source, *flags):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'main.rt'
            path.write_text(source)
            return subprocess.run([sys.executable, '-m', 'rattlec', 'run', str(path),
                                   '--out-dir', str(Path(folder)/'build'), *flags],
                                  capture_output=True, timeout=60)

    def test_copy_not_clone(self):
        result = self.run_source('''
use core::slice::fill_copies;
#[derive(Copy)] struct Mark(u8);
impl Clone for Mark { fn clone(&self) -> Self { Mark(0) } }
fn main() { let mut cells = [Mark(1); 32]; fill_copies(&mut cells, Mark(7)); assert!(cells.iter().all(|cell| cell.0 == 7)); }
''')
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))

    def test_unsafe_operations_only_opt_in(self):
        source = '''
use core::operations::{addr, with_addr, load, store};
use core::{ptr, slice};
fn main() {
    let mut x = 0u16;
    unsafe {
        let p = &raw mut x;
        store(with_addr(p, addr(p)), 7);
        assert!(load(p) == 7);
        slice::copy_to_raw(&[8u16], p);
        assert!(load(p) == 8);
        ptr::copy_nonoverlapping(ptr::null::<u16>(), ptr::null_mut::<u16>(), 0);
    }
}
'''
        rejected = self.run_source(source)
        self.assertNotEqual(rejected.returncode, 0)
        result = self.run_source(source, '--compatibility')
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
