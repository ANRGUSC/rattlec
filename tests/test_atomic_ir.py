"""PC-level tests independent of the model explorer and Rust toolchain."""
import json
from pathlib import Path
import unittest

from rattlec.atomic_ir import lower


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def sample(name):
    return (EXAMPLES / f"{name}.rt").read_text(encoding="utf8")


def model(worker, helper="", right="|| {}"):
    return lower(f"""
        use std::thread;
        use std::sync::atomic::{{Ordering, AtomicU32}};
        static N: AtomicU32 = AtomicU32::new(7);
        fn main() {{ thread::join(|| work(), {right}); }}
        fn work() {{ {worker} }}
        {helper}
    """, "tiny.rt")


class AtomicIR(unittest.TestCase):
    def test_starvation_control_flow(self):
        ir = lower(sample("starvation"))
        self.assertEqual(json.loads(json.dumps(ir)), ir)
        self.assertEqual(ir["initial"], {"LOCK": 0, "GRANTS_L": 0})
        greedy, waiter = ir["threads"]
        self.assertEqual((greedy["name"], waiter["name"]), ("greedy", "waiter"))
        for worker in ir["threads"]:
            self.assertEqual(worker["entry"], 0)
            cas = worker["code"][0]
            self.assertEqual((cas["op"], cas["var"], cas["ok"], cas["fail"]),
                             ("cas", "LOCK", 1, 0))
            self.assertIn("compare_exchange", sample("starvation").splitlines()[cas["line"] - 1])
        self.assertEqual(greedy["code"][1]["var"], "GRANTS_L")
        self.assertEqual(greedy["code"][2]["next"], 0)
        self.assertEqual(waiter["code"][1]["next"], -1)

    def test_livelock_and_bounded_variant(self):
        source = sample("livelock")
        bump, churn = lower(source)["threads"]
        load, cas, done = bump["code"]
        self.assertEqual(load["dest"], "seen")
        self.assertEqual(cas["expected"], "seen")
        self.assertEqual(cas["value"], {"add": ["seen", 1]})
        self.assertEqual((cas["ok"], cas["fail"]), (2, 0))
        self.assertEqual(done["next"], -1)
        self.assertEqual(churn["code"][0]["next"], 0)

        source = "const K: usize = 3;\n" + source.replace(
            "loop { V.fetch_add(1,", "for _ in 0..K { V.fetch_add(7,")
        code = lower(source.replace("churn", "interfere"))["threads"][1]["code"]
        self.assertEqual([(x["value"], x["next"]) for x in code],
                         [(7, 1), (7, 2), (7, -1)])

    def test_else_and_break(self):
        ir = model("""
            loop {
                if N.compare_exchange(2, 3, Ordering::SeqCst, Ordering::SeqCst).is_err() {
                    continue;
                } else {
                    break;
                }
            }
            N.store(4, Ordering::SeqCst);
        """)
        code = ir["threads"][0]["code"]
        self.assertEqual((code[0]["ok"], code[0]["fail"]), (1, 0))
        self.assertEqual(code[1]["value"], 4)
        self.assertEqual(code[1]["next"], -1)
        self.assertEqual(ir["threads"][1]["entry"], -1)

    def test_inlining_and_local_scope(self):
        code = model("""
            let x = N.load(Ordering::SeqCst);
            update();
            N.store(x, Ordering::SeqCst);
        """, """fn update() {
            let x = N.load(Ordering::SeqCst);
            N.store(x + 1, Ordering::SeqCst);
            return;
        }""")["threads"][0]["code"]
        self.assertEqual(code[0]["dest"], code[-1]["value"])
        self.assertNotEqual(code[0]["dest"], code[1]["dest"])
        self.assertEqual(code[2]["value"], {"add": [code[1]["dest"], 1]})
        self.assertEqual([step["next"] for step in code], [1, 2, 3, -1])

    def test_no_shared_effect_is_distinct_from_divergence(self):
        left, right = model("for _ in 0..0 { N.store(3, Ordering::SeqCst); }",
                            right="|| { loop {} }")["threads"]
        self.assertEqual((left["entry"], left["code"]), (-1, []))
        self.assertEqual((right["code"][0]["op"], right["code"][0]["next"]), ("skip", 0))

    def test_fail_closed(self):
        for worker in [
            "N.store(0, Ordering::Relaxed);", "unsafe { N.store(0, Ordering::SeqCst); }",
            "break;", "missing();", "work();", "let x = 3;",
            "N.store(unknown, Ordering::SeqCst);", "for _ in 0..100000 { }",
            "N.fetch_sub(1, Ordering::SeqCst);",
            "if N.compare_exchange_weak(0, 1, Ordering::SeqCst, Ordering::SeqCst).is_ok() {}",
        ]:
            with self.subTest(worker=worker), self.assertRaisesRegex(ValueError, "tiny.rt:"):
                model(worker)
        with self.assertRaisesRegex(ValueError, "runtime contract"):
            lower(sample("starvation").replace("fn waiter() -> u32",
                                               "fn waiter() -> u32 ensures { result ≡ 0 }"))
        with self.assertRaises(ValueError):
            lower(sample("threads"))


if __name__ == "__main__":
    unittest.main()
