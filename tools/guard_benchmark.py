"""Measure native preview guard detections and false alarms on paired inputs.

Run from the repository root with python3 -m tools.guard_benchmark.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import re
from pathlib import Path

from fixtures.compatibility import Case, run_case


def pairs(i):
    """Yield family, guard, expected good exit and independent .rt programs.

    Each pair changes one argument or one implementation expression.
    Neither side depends on arithmetic overflow or out-of-bounds indexing.
    """
    def pre(family, signature, check, body, valid, broken, expected):
        fn = f"fn target({signature}) -> u8\n    requires {{ {check} }}\n{{ {body} }}\n"

        def source(args):
            return fn + f"fn main() -> u8 {{ target({args}) }}\n"

        return family, "requires", expected, source(valid), source(broken)

    def post(family, signature, check, valid, broken, caller, expected):
        fn = f"fn target({signature}) -> u8\n    ensures {{ {check} }}\n"

        def source(body):
            return fn + f"{{ {body} }}\nfn main() -> u8 {{ {caller} }}\n"

        return family, "ensures", expected, source(valid), source(broken)

    yield pre("exclusive_limit", "n: u8", f"n < {i + 1}", "n", i, i + 1, i)
    yield pre("ordered_pair", "p: (u8, u8)", "p.0 ≤ p.1", "p.1",
              f"({i}, {i + 1})", f"({i + 2}, {i + 1})", i + 1)
    yield pre("window", "n: u8, base: u8", "base ≤ n × n < base + 4", "n",
              f"{i + 3}, {i}", f"{i + 4}, {i}", i + 3)
    yield pre("stride", "n: u8", "n % 4 ≡ 0", "n",
              i * 4, i * 4 + 1, i * 4)
    yield pre("slice_length", "buf: &[u8], count: u8", "count ≤ buf.len()", "count",
              f"&[0; {i}], {i}", f"&[0; {i}], {i + 1}", i)

    call = f"target({i})"
    yield post("increment", "n: u8", "result ≡ n + 1",
               "n + 1", "n + 2", call, i + 1)
    yield post("scale", "n: u8", "result ≡ n * 3",
               "n * 3", "n * 2", call, i * 3)
    yield post("early_return", "n: u8", "result ≡ n",
               "if n != 0 { return n; } 0", "if n != 0 { return n - 1; } 0", call, i)
    yield post("tuple_sum", "p: (u8, u8)", "result ≡ p.0 + p.1",
               "p.0 + p.1", "p.0 + p.0", f"target(({i}, {i + 1}))", 2 * i + 1)
    yield post("mutable_snapshot", "n: &mut u8", "n.new ≡ n.old + 1",
               "*n += 1; *n", "*n += 2; *n", f"let mut x = {i}; target(&mut x)", i + 1)


def corpus():
    for i in range(1, 21):
        for family, kind, expected, good, bad in pairs(i):
            name = f"{family}_{i:02d}"
            yield Case(kind, name + "_control.rt", good, exit_code=expected)
            yield Case(kind, name + "_fault.rt", bad, panic=f"rattlec: {kind} failed at line 2")


def measure(case):
    status, detail = run_case(case)
    if status == "pass":
        outcome = "detected" if case.panic else "clean"
    elif re.search(r"rattlec: (?:requires|ensures) failed at line \d+", detail) and status in {
        "unexpected_exit", "unexpected_stderr", "expected_panic_missing"
    }:
        outcome = "wrong_guard" if case.panic else "false_alarm"
    elif status == "expected_panic_missing" and re.fullmatch(r"exit \d+\n?", detail):
        outcome = "missed"
    else:
        outcome = "error"
    return dict(name=case.name, kind=case.group, fault=bool(case.panic), outcome=outcome,
                status=status, detail=detail[-1200:], sha256=hashlib.sha256(case.source.encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--out", type=Path, default=Path("target/guard-benchmark.json"))
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(measure, corpus()))
    counts = Counter(row["outcome"] for row in rows)
    report = dict(counts=counts, by_kind={
        k: Counter(row["outcome"] for row in rows if row["kind"] == k)
        for k in ("requires", "ensures")
    }, cases=rows)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(dict(counts=counts, by_kind=report["by_kind"])))
    for row in rows:
        if row["outcome"] not in {"detected", "clean"}:
            print(row["name"], row["status"], row["detail"])
    return int(counts != {"clean": 200, "detected": 200})


if __name__ == "__main__":
    raise SystemExit(main())
