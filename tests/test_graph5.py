"""Shared scheduler semantics for the two frontends."""
import unittest

from rattlec.atomic_ir import lower
from rattlec.extract import explore


class LocalControl(unittest.TestCase):
    def test_helper_and_local_comparison_use_saved_word(self):
        model = lower("""
        use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
        static X: AtomicU32 = AtomicU32::new(0);
        static Y: AtomicU32 = AtomicU32::new(0);
        fn check() {
            let seen = X.load(SeqCst);
            if seen != 4 { Y.store(2, SeqCst); }
            else { Y.store(3, SeqCst); }
        }
        fn main() { thread::join(|| { check(); }, || { X.store(1, SeqCst); }); }
        """)
        graph = explore(model)
        self.assertEqual({e["action"] for e in graph["edges"]},
                         {"load_check", "store_check", "store_right"})
        self.assertEqual({s["label"].split(" | ")[0] for s in graph["states"]
                          if len(s["props"]) == 2}, {"X=1, Y=2", "X=1, Y=3"})

    def test_local_divergence_rejected(self):
        model = lower("""
        static X: AtomicU32 = AtomicU32::new(0);
        fn main() { thread::join(|| {
            let seen = X.load(SeqCst);
            while seen == 0 {}
        }, || {}); }
        """)
        with self.assertRaisesRegex(ValueError, "non-progressing"):
            explore(model)
