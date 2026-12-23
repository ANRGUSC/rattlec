"""Reproduce a finite terminal schedule on trusted Rust-compatible Rattle workers."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .atomic_ir import lower
from .frontend import erase
from .contract_map import validate_map


def schedule(graph, indices):
    if not graph["complete"] or graph.get("harness") != "main::join":
        raise ValueError("expected a complete joined MIR graph")
    words = sorted(graph["machines"]["initial"])
    if not words or any(not re.fullmatch("[A-Z][A-Z0-9_]*", name) for name in words):
        raise ValueError("unsupported word name")
    threads = graph["threads"]
    if len(threads) != 2 or len(set(threads)) != 2:
        raise ValueError("expected two distinct workers")
    def snapshot(state):
        return [graph["states"][state]["shared"][w] for w in words]
    current = graph["initial"]
    plan = []
    expected = [f"initial {snapshot(current)}"]
    for index in indices:
        if type(index) is not int or not 0 <= index < len(graph["edges"]):
            raise ValueError("invalid edge index")
        edge = graph["edges"][index]
        if edge["from"] != current:
            raise ValueError("disconnected replay")
        current = edge["to"]
        worker = threads.index(edge["thread"])
        plan.append(worker)
        action = edge["action"].removesuffix("_" + edge["thread"])
        code = graph["machines"]["threads"][worker]["code"]
        names = {c["var"] for c in code if c.get("offset") == edge["offset"] and "var" in c}
        if len(names) != 1:
            raise ValueError("unresolved MIR event")
        expected.append(f"{worker} {action} {names.pop()} {snapshot(current)}")
    if any(e["from"] == current for e in graph["edges"]):
        raise ValueError("replay requires a terminating trace")
    return words, plan, expected


def replay(source, graph, indices):
    return replay_many(source, graph, [indices])[0]


def replay_many(source, graph, traces):
    """Compile once, but start a clean process for every schedule."""
    words, _, _ = schedule(graph, traces[0])
    ir = lower(source)
    if ir["initial"] != graph["machines"]["initial"] or [w["name"] for w in ir["threads"]] != graph["threads"]:
        raise ValueError("source workers or initial words differ")
    rust, _ = erase(source)
    for marker in ("use std::sync::atomic::{AtomicU32, Ordering};", "use std::thread;", "fn main()"):
        if rust.count(marker) != 1:
            raise ValueError(f"expected one {marker}")
        rust = rust.replace(marker, "fn worker_main()" if marker.startswith("fn ") else "")
    values = ", ".join(f"{w}.0.load(Ordering::SeqCst)" for w in words)
    names = "".join(f'if std::ptr::eq(w, &{w}) {{ return "{w}"; }}' for w in words)
    program = Path(__file__).with_suffix(".rs").read_text() + f"""

fn snapshot() -> [u32; {len(words)}] {{ [{values}] }}
fn word_name(w: &AtomicU32) -> &'static str {{ {names} panic!("unknown word") }}
""" + rust
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "workers"
        subprocess.run(["rustc", "--edition=2024", "-Adead_code", "-o", exe, "-"],
                       input=program, text=True, check=True, timeout=60)
        outcomes = []
        for indices in traces:
            _, plan, expected = schedule(graph, indices)
            observed = subprocess.run([exe, *map(str, plan)], capture_output=True,
                                      text=True, timeout=5, check=True)
            if observed.stderr or observed.stdout.splitlines() != expected:
                raise ValueError(f"native events differ: expected {expected}, saw {observed.stdout!r}")
            outcomes.append(expected)
        return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "graph", "report"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--checker", default="model-checker/target/debug/rattlec-check")
    args = parser.parse_args()
    graph = json.loads(args.graph.read_text())
    report = json.loads(args.report.read_text())
    if (report.get("verdict") != "Violated" or not report.get("replayed") or
            not graph.get("artifact_sha256") or report.get("artifact_sha256") != graph["artifact_sha256"] or
            report.get("contracts") != graph.get("contracts")):
        parser.error("expected a replayed violation from the same artifact and contracts")
    metadata = json.loads(args.source.with_name("contracts.json").read_text())
    validate_map(args.source, args.source.with_name("crate.rtb"), metadata)
    if graph["artifact_sha256"] != metadata["artifact_sha256"] or not graph.get("contracts"):
        parser.error("expected matching source and contract graph")
    # Obtain edge IDs from the checker, never trust the human-readable prefix.
    checked = subprocess.run([args.checker, args.graph, "--always", "contracts_ok",
                              "--replay", args.report], capture_output=True, text=True, timeout=60)
    if checked.returncode != 1:
        parser.error("SRTL rejected the saved counterexample")
    report = json.loads(checked.stdout)
    if not report["cycle"] or any(e["edge"] is not None for e in report["cycle"]):
        parser.error("only terminal stuttering cycles are supported")
    events = replay(args.source.read_text(), graph, [e["edge"] for e in report["prefix"]])
    print(json.dumps({"native_events": events, "matched": True}))


if __name__ == "__main__":
    main()
