"""Check atomic read-modify-write result binding at the source boundary."""
import unittest

from rattlec.atomic_ir import lower
from rattlec.extract import explore


def model(op):
    return lower("""
    use std::thread;
    use std::sync::atomic::{Ordering, AtomicU32};
    static X: AtomicU32 = AtomicU32::new(3);
    static Y: AtomicU32 = AtomicU32::new(0);
    fn main() {
        thread::join(|| {
            let old = X.""" + op + """;
            Y.store(old, Ordering::SeqCst);
        }, || {});
    }
    """)


class ReadModifyWrite(unittest.TestCase):
    def test_pre_step_value(self):
        for method, after in (("swap", 2), ("fetch_add", 1)):
            with self.subTest(method=method):
                graph = explore(model(method + "(2, Ordering::SeqCst)"))
                self.assertEqual(len(graph["states"]), 3)
                self.assertEqual(graph["edges"][0]["action"], method + "_left")
                self.assertEqual(graph["states"][-1]["label"].split(" | ")[0],
                                 f"X={after}, Y=3")

    def test_reject_unsupported(self):
        for op in ("swap(2, Ordering::Acquire)", "store(2, Ordering::SeqCst)",
                   "fetch_add(2, Ordering::Relaxed)"):
            with self.subTest(op=op), self.assertRaises(ValueError):
                model(op)
