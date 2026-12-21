import json
from pathlib import Path
import unittest

from rattlec.frontend import erase
from rattlec.lexer import matching, tokenize


class LexerTests(unittest.TestCase):
    def test_delimiters_inside_literals_and_comments(self):
        code = r"""fn f<'a>(buf: &'a str) {
    let text = br##"a "# [ ] }"##;
    /* { /* } */ ] */ let ch = b'}'; // ]
    let x = '\u{7b}'; let y = "\"}";
    'again: loop { break 'again; }
}"""
        tokens = tokenize(code)
        self.assertEqual(len(matching(tokens)), 6)
        self.assertEqual([t.text for t in tokens if t.kind == "lifetime"],
                         ["'a", "'a", "'again", "'again"])
        for token in tokens:
            self.assertEqual(code[token.start:token.end], token.text)
            self.assertEqual(code[:token.start].count("\n") + 1, token.line)
        self.assertEqual(erase(code)[0], code)

    def test_opaque_antt_comments_and_escaped_names(self):
        src = '''fn f() requires {
   -- }
   {- {- { -} )) -} «}» "{" b'}' record { x = y }
} { println!("ghost {{}}"); }'''
        tokens = tokenize(src, rattle=True)
        self.assertEqual(sum(t.kind == "antt" for t in tokens), 1)
        rust, rows = erase(src)
        self.assertIn('println!("ghost {{}}");', rust)
        self.assertNotIn("record", rust)
        self.assertEqual(rows[0]["status"], "proof-only")
        self.assertEqual(src.count("\n"), rust.count("\n"))

    def test_invalid_source_has_location(self):
        for suffix in ["{", "/*", '"', 'r#"abc"', "requires { abc", "ensures {}", "[)", ")"]:
            with self.subTest(suffix=suffix):
                with self.assertRaisesRegex(ValueError, "test.rt:2:"):
                    erase("// test\nfn test() " + suffix, "test.rt")


class FrontendTests(unittest.TestCase):
    def test_generics_lifetimes_and_named_clauses(self):
        src = """#[total]
fn apply<'a, F: Fn(u8) -> u8>(x: &'a u8, f: F) -> u8
    where F: Copy,
    requires small { x.now < 12 }
    ensures fixed { result ≡ x.now }
    total_if { ⊤ }
{ f(*x) }"""
        rust, rows = erase(src)
        self.assertIn("fn apply<'a, F: Fn(u8) -> u8>(x: &'a u8, f: F) -> u8", rust)
        self.assertIn("where F: Copy,", rust)
        self.assertEqual([r["status"] for r in rows],
                         ["metadata", "runtime", "runtime", "proof-only"])
        self.assertEqual(rows[1]["name"], "small")
        self.assertEqual(rows[2]["function"], "apply")
        self.assertEqual(rust.count("assert!("), 2)
        self.assertEqual(rust.count("f(*x)"), 1)

    def test_ghost_items_parameters_and_arguments(self):
        src = """ghost { from std.List use map };
#[derive(Drop, Clone, Debug)]
struct Even {
    n: u8,
    pub(crate) ghost even: { n % 2 ≡ 0 },
}
trait Score {
    ghost value: { Self → ℕ } = { λ it. it.n };
    fn get(&self) -> u8 ensures { result ≡ value self.now };
}
impl Score for Even {
    ghost value = { λ it. it.n };
    fn get(&self) -> u8 { self.n }
}
fn f(ghost t: { 1 < 2 }, x: /*ok*/ u8) -> u8
    ghost limit: { ℕ }
    requires { x < limit }
    ensures { result ≡ x }
{ x }
fn caller() -> u8 { f(ghost { 5 }, 1) }"""
        rust, rows = erase(src)
        self.assertNotIn("ghost", rust)
        self.assertNotIn("pub(crate)", rust)
        self.assertIn("#[derive(Clone, Debug)]", rust)
        self.assertIn("fn get(&self) -> u8", rust)
        self.assertIn("self.n", rust)
        self.assertEqual(rust.count("assert!("), 1)
        self.assertEqual(sum(r["kind"] == "ghost" for r in rows), 7)
        self.assertIn("λ it. it.n", [r.get("default") for r in rows])
        self.assertRegex(rust, r"f\(\s*1\)")

    def test_dialects(self):
        rs = "fn requires(ghost: u8) -> u8 { ghost }"
        self.assertEqual(erase(rs, "a.rs"), (rs, []))
        rt = "#![dialect(Rust)]\nfn f() -> u8 ensures { result ≡ 1 } { 1 }"
        rust, rows = erase(rt, "a.rt")
        self.assertNotIn("dialect", rust)
        self.assertEqual(rows[1]["status"], "runtime")

    def test_declaration_and_ordinary_identifier(self):
        src = """trait T {
    fn make<U>() -> u8 where U: Copy ghost n: { ℕ };
}
fn body() { let spec = true; if spec { println!("ok"); } }"""
        rust, rows = erase(src)
        self.assertRegex(rust, r"where U: Copy\s+;")
        self.assertEqual(rows[0]["function"], "make")
        self.assertIn("if spec {", rust)

    def test_nested_closure_and_async_contracts(self):
        src = """async fn f() -> u8 ensures { result ≡ 2 } {
    let bump = |x: u8| -> u8
        requires { x < 200 }
        ensures { result ≡ x + 1 }
    { if x == 0 { return 1; } x + 1 };
    async move total_if { ⊤ } { bump(1) }.await
}"""
        rust, rows = erase(src)
        self.assertEqual([r["function"] for r in rows],
                         ["f", "<closure>", "<closure>", "<async>"])
        self.assertEqual(rust.count("assert!("), 3)
        self.assertIn("return 1", rust)
        self.assertIn("bump(1)", rust)

    def test_unsafe_preservation_and_proof_notes(self):
        src = """#![never_panics]
unsafe impl Send for Token {}
unsafe fn f(p: *mut u8)
    requires* { specs.memory p }
    ensures* aligned { specs.memory p }
    for 'a { x }
    spec rows { some }
    always io { stuff }
{
    prove! { let t = record { n = 1 } in t.n ≡ 1 };
    'outer: loop { unsafe { *p = 4; } break 'outer; }
}"""
        rust, rows = erase(src)
        self.assertIn("unsafe impl Send", rust)
        self.assertIn("unsafe { *p = 4; }", rust)
        self.assertNotIn("prove!", rust)
        self.assertEqual([r["kind"] for r in rows], [
            "never_panics", "requires*", "ensures*", "for", "spec", "always", "prove", "loop"])
        self.assertEqual(rows[-1]["label"], "'outer")

    def test_first_programs_erase_without_body_changes(self):
        fixtures = Path(__file__).resolve().parents[1] / "fixtures/upstream/first_programs.json"
        for name, case in json.loads(fixtures.read_text()).items():
            with self.subTest(name=name):
                src = case["source"]
                rust, rows = erase(src, name + ".rt")
                self.assertTrue(all(r["kind"] in ("loop", "dialect") for r in rows))
                self.assertEqual(rust, src.replace("#![dialect(Rust)]", " "))


if __name__ == "__main__":
    unittest.main()
