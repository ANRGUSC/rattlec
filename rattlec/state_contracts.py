"""Evaluate explicit model contracts with the preview's checked predicate compiler."""
from pathlib import Path
import re
import subprocess
import tempfile

from .contracts import Binding, Parser, ProofOnly


def annotate(graph, invariants, ensures):
    if not graph["complete"]:
        raise ValueError("state limit reached before contract evaluation")
    words = sorted(graph["machines"]["initial"])
    if not words or any(not re.fullmatch("[A-Z][A-Z_0-9]*", w) for w in words):
        raise ValueError("state contracts require uppercase ASCII atomic names")
    states = graph["states"]
    done = {"done_" + name for name in graph["threads"]}
    finished = [done.issubset(s["props"]) for s in states]
    if ensures and not any(finished):
        raise ValueError("no reachable all-workers-returned state for postconditions")
    scope = {word: Binding("u32") for word in words}
    expressions, metadata = [], []
    for kind, clauses in (("invariant", invariants), ("ensures", ensures)):
        for i, clause in enumerate(clauses):
            name = f"{kind}_{i}"
            try:
                expr = Parser(clause, scope, False, len(metadata)).assertion()
            except ProofOnly as exc:
                raise ValueError(f"unsupported {name}: {exc}") from exc
            if kind == "ensures":
                expr = f"!finished || ({expr})"
            expressions.append(expr)
            metadata.append(dict(name=name, kind=kind, predicate=clause))
    if not metadata:
        raise ValueError("empty contract list")
    # Only validated word names and parser-generated expressions enter this code.
    # Values travel via stdin, independently of the human-readable state labels.
    bindings = "\n".join(f"let {w}: u32 = fields.next().unwrap().parse().unwrap();" for w in words)
    program = """
#![allow(non_snake_case, unused_variables, unused_parens)]
fn main() {
    for line in std::io::stdin().lines() {
        let line = line.unwrap();
        let mut fields = line.split_whitespace();
        let finished = fields.next().unwrap() == "1";
        %s
        for ok in [%s] { print!("{}", u8::from(ok)); }
        println!();
    }
}
""" % (bindings, ", ".join(expressions))
    rows = [" ".join([str(int(end)), *(str(s["shared"][w]) for w in words)])
            for s, end in zip(states, finished)]
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "evaluate"
        for cmd, data in ((["rustc", "--edition=2024", "-o", exe, "-"], program),
                          ([exe], "\n".join(rows) + "\n")):
            try:
                proc = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=60)
            except subprocess.TimeoutExpired as exc:
                raise ValueError("state contract evaluation timed out") from exc
            if proc.returncode:
                raise ValueError("state contract evaluation failed: " + proc.stderr[:1200])
    results = proc.stdout.splitlines()
    if len(results) != len(states) or any(len(r) != len(metadata) or set(r) - set("01") for r in results):
        raise ValueError("incomplete state contract results")
    graph["contracts"] = dict(clauses=metadata, completed_states=sum(finished))
    graph["propositions"].extend([m["name"] for m in metadata] + ["contracts_ok"])
    for state, result in zip(states, results):
        state["props"].extend(m["name"] for m, bit in zip(metadata, result) if bit == "1")
        if "0" not in result:
            state["props"].append("contracts_ok")
