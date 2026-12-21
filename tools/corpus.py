"""Cases for the design's six suites. All generated programs terminate and are deterministic."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import random

from rattlec.lexer import CLAUSES, tokenize


@dataclass(frozen=True)
class Case:
    suite: str
    name: str
    source: str | Path
    expected_exit: int | None = None
    negative: bool = False


def strip_contracts(text: str) -> str:
    """Keep source locations and Rattle syntax. The two compilers get identical input."""
    tokens = tokenize(text, rattle=True)
    chars = list(text)
    for index, tok in enumerate(tokens):
        if tok.kind != "antt":
            continue
        first = index - 1
        if first and tokens[first - 1].text in ("requires", "ensures", "always"):
            first -= 1  # named or starred clause
        if tokens[first].text in CLAUSES:
            for pos in range(tokens[first].start, tok.end):
                if chars[pos] != "\n":
                    chars[pos] = " "
    return "".join(chars)


def stage(case: Case, work: Path) -> Path:
    if isinstance(case.source, str):
        path = work / "src/main.rt"
        path.parent.mkdir(parents=True)
        src = strip_contracts(case.source) if case.suite == "S2" else case.source
        path.write_text(src, encoding="utf-8")
        return path
    if case.suite != "S2":
        return case.source
    # Copy only src/. Never open any proofs, lemmas or specs.
    base = case.source.parent
    for src in base.rglob("*"):
        if src.is_file() and not {"proofs", "lemmas", "specs"}.intersection(src.relative_to(base).parts):
            dst = work / "src" / src.relative_to(base)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.suffix == ".rt":
                dst.write_text(strip_contracts(src.read_text(encoding="utf-8")), encoding="utf-8")
            else:
                dst.write_bytes(src.read_bytes())
    return work / "src" / case.source.name


def upstream(root: Path, suite: str):
    if suite == "S4":
        for path in sorted((root / "tests/errors").rglob("*")):
            if path.suffix in (".rt", ".rs") and path.with_suffix(".stderr").is_file():
                yield Case(suite, str(path.relative_to(root)), path, negative=True)
    elif suite in ("S1", "S2", "S5"):
        for parent in ("tests/programs", "tests/first_programs", "examples"):
            for path in sorted((root / parent).rglob("main.*")):
                if path.parent.name != "src" or path.suffix not in (".rt", ".rs"):
                    continue
                if suite == "S5" and path.parent.parent.name not in {"counter", "dekker", "mutex", "queue"}:
                    continue
                yield Case(suite, str(path.relative_to(root)), path)


def generated(seed: int, count: int):
    """Bounded expression grammar with integer, lifetime, and scoped thread contexts."""
    rng = random.Random(seed)

    def expression(depth):
        if not depth or rng.random() < 0.25:
            n = rng.randrange(1, 12)
            return str(n), n
        a, x = expression(depth - 1)
        b, y = expression(depth - 1)
        op, value = rng.choice([("+", x + y), ("^", x ^ y), ("|", x | y)])
        return f"({a} {op} {b})", value

    for i in range(count):
        expr, result = expression(3)  # <= 8 leaves, sum <= 88
        context = i % 3
        helper = ("", "fn keep<'a>(a: &'a u8) -> &'a u8 { a }\n", "use std::thread;\n")[context]
        statement = ("value", "*keep(&value)",
                     "let (a, _) = thread::join(|| value, || 0u8);\n    a")[context]
        src = f"{helper}fn main() -> u8 {{\n    let value: u8 = {expr};\n    {statement}\n}}\n"
        yield Case("S6", f"seed-{seed}-{i}", src, result)


def builtins(suite: str, seed: int, count: int):
    if suite in ("S1", "S2"):
        yield Case(suite, "identity",
                   "#[total]\nfn identity(n: u8) -> u8 ensures { result ≡ n } { n }\n"
                   "fn main() -> u8 { identity(7) }\n", 7)
        yield Case(suite, "branch",
                   "fn sign(n: u8) -> u8 requires { n < 10 } { if n == 0 { 0 } else { 1 } }\n"
                   "fn main() -> u8 { sign(3) }\n", 1)
    elif suite == "S3":
        yield Case(suite, "conditional-loan",
                   "fn select(a: &mut u8, done: bool) -> &mut u8 {\n"
                   "    if done { let r = &mut *a; return r; } *a = 9; a\n}\n"
                   "fn main() -> u8 { let mut x = 1; *select(&mut x, false) }\n", 9)
        yield Case(suite, "two-phase",
                   "fn main() -> u8 { let mut a = Vec::new(); a.push(a.len() as u8); a[0] }\n", 0)
        yield Case(suite, "static-closure",
                   "fn bad(x: &u8) -> impl Fn() -> u8 + 'static { move || *x }\n"
                   "fn main() -> u8 { 0 }\n", negative=True)
        yield Case(suite, "double-loan",
                   "fn main() -> u8 { let mut x = 0; let a = &mut x; let b = &mut x; *a + *b }\n",
                   negative=True)
        yield Case(suite, "pinned-local-escape",
                   "fn bad() -> &pin mut u8 { let mut n = 0; &pin mut n }\n"
                   "fn main() -> u8 { 0 }\n", negative=True)
    elif suite == "S4":
        for name, body in [("syntax", "let x = ; 0"), ("type", "let x: u8 = true; x"),
                           ("immutable", "let x = 1; x = 2; x"), ("missing", "not_declared")]:
            yield Case(suite, name, f"fn main() -> u8 {{ {body} }}\n", negative=True)
    elif suite == "S5":
        yield Case(suite, "atomic",
                   "use std::sync::atomic::{AtomicU32, Ordering};\nuse std::thread;\n"
                   "fn main() -> u8 {\n    let x = AtomicU32::new(0);\n"
                   "    thread::join(|| x.fetch_add(1, Ordering::SeqCst),\n"
                   "                 || x.fetch_add(1, Ordering::SeqCst));\n"
                   "    x.load(Ordering::SeqCst) as u8\n}\n", 2)
    elif suite == "S6":
        yield from generated(seed, count)
