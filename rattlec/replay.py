"""Reproduce a finite schedule on trusted Rust-compatible Rattle workers."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile

from .atomic_ir import lower
from .frontend import erase
from .contract_map import validate_map


def schedule(graph, indices, *, prefix=False):
    if (not graph["complete"] and not prefix) or graph.get("harness") != "main::join":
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
    if not prefix and any(e["from"] == current for e in graph["edges"]):
        raise ValueError("replay requires a terminating trace")
    return words, plan, expected


def replay(source, graph, indices):
    return replay_many(source, graph, [indices])[0]


def replay_many(source, graph, traces, *, prefix=False, project=False):
    """Compile once, but start a clean process for every schedule."""
    words, _, _ = schedule(graph, traces[0], prefix=prefix)
    ir = lower(source)
    if ir["initial"] != graph["machines"]["initial"] or [w["name"] for w in ir["threads"]] != [w["name"] for w in graph["machines"]["threads"]]:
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
            _, plan, expected = schedule(graph, indices, prefix=prefix)
            observed = subprocess.run([exe, "prefix" if prefix else "terminal", *map(str, plan)], capture_output=True,
                                      text=True, timeout=5, check=True)
            events = observed.stdout.splitlines()
            compared = events
            if project:
                modulus = graph["bounds"]["modulus"]
                compared = []
                for event in events:
                    label, _, values = event.partition("[")
                    words_now = json.loads("[" + values)
                    compared.append(label + str([value % modulus for value in words_now]))
            if observed.stderr or compared != expected:
                raise ValueError(f"native events differ: expected {expected}, saw {observed.stdout!r}")
            outcomes.append(events)
        return outcomes


def validate_graph(graph, artifact):
    """Recompute transitions and predicate results before trusting a witness."""
    from .extract import explore
    from .graph_mir import lower_mir
    from .mir_analysis import analyze
    from .state_contracts import annotate

    analysis = analyze(artifact)
    model = lower_mir(analysis)
    fresh = explore(model, names=graph["threads"], source=graph["source"], modulus=graph["bounds"]["modulus"],
                    limit=graph["bounds"]["state_limit"])
    fresh.update(backend="upstream-mir", compiler=analysis["compiler"],
                 artifact_sha256=analysis["artifact_sha256"], harness="main::join")
    if "contracts" in graph:
        clauses = graph["contracts"]["clauses"]
        annotate(fresh, *([c["predicate"] for c in clauses if c["kind"] == kind]
                      for kind in ("invariant", "ensures")))
    if fresh != graph:
        raise ValueError("graph differs from regenerated MIR transitions or contracts")


def terminal_indices(graph, report):
    """Terminal completion can start in the prefix, before the lasso cycle."""
    state = graph["initial"]
    active = {edge["from"] for edge in graph["edges"]}
    indices = []
    if not report["cycle"]:
        raise ValueError("missing terminal cycle")
    for part in ("prefix", "cycle"):
        for hop in report[part]:
            index = hop["edge"]
            if hop["from"] != state:
                raise ValueError("disconnected witness")
            if index is None:
                if state in active or hop["to"] != state or hop["action"] != "stutter":
                    raise ValueError("invalid terminal completion")
                continue
            if part == "cycle" or type(index) is not int or not 0 <= index < len(graph["edges"]):
                raise ValueError("expected finite prefix and terminal stuttering cycle")
            edge = graph["edges"][index]
            if any(hop[k] != edge[k] for k in ("from", "to", "thread", "action")):
                raise ValueError("witness does not match graph")
            state = edge["to"]
            indices.append(index)
    return indices


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source", "graph", "report"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--checker", default="model-checker/target/debug/rattlec-check")
    parser.add_argument("--cycles", type=int, help="replay 1–64 real lasso cycles as a finite prefix")
    args = parser.parse_args()
    if args.cycles is not None and not 1 <= args.cycles <= 64:
        parser.error("expected 1–64 cycles")
    graph = json.loads(args.graph.read_text())
    report = json.loads(args.report.read_text())
    if (report.get("verdict") != "Violated" or not report.get("replayed") or
            not graph.get("artifact_sha256") or report.get("artifact_sha256") != graph["artifact_sha256"] or
            report.get("contracts") != graph.get("contracts")):
        parser.error("expected a replayed violation from the same artifact and contracts")
    metadata = json.loads(args.source.with_name("contracts.json").read_text())
    validate_map(args.source, args.source.with_name("crate.rtb"), metadata)
    if graph["artifact_sha256"] != metadata["artifact_sha256"]:
        parser.error("expected matching source and contract graph")
    validate_graph(graph, args.source.with_name("crate.rtb"))
    # Obtain edge IDs from the checker, never trust the human-readable prefix.
    op = report.get("operator")
    if args.cycles is None:
        if op != "always" or report["goal"] != "contracts_ok" or not graph.get("contracts"):
            parser.error("expected an --always contracts_ok violation")
        query = ["--always", "contracts_ok"]
    else:
        if op == "eventually":
            query = ["--eventually", report["goal"]]
        elif op == "response":
            query = ["--response", report["request"], report["goal"]]
        else:
            parser.error("cycle replay expects an eventuality or response")
        query.extend(["--fair", report["fair"]])
        for action in report["strong_actions"]:
            query.extend(["--strong-action", action])
    checked = subprocess.run([args.checker, args.graph, *query, "--replay", args.report],
                             capture_output=True, text=True, timeout=60)
    if checked.returncode != 1:
        parser.error("SRTL rejected the saved counterexample")
    report = json.loads(checked.stdout)
    if args.cycles is None:
        events = replay(args.source.read_text(), graph, terminal_indices(graph, report))
        result = dict(comparison="exact", terminal=True)
    else:
        hops = report["prefix"] + report["cycle"] * args.cycles
        if not report["cycle"] or any(h["edge"] is None for h in hops):
            parser.error("expected a cycle of real worker operations")
        indices = [h["edge"] for h in hops]
        events, = replay_many(args.source.read_text(), graph, [indices], prefix=True, project=True)
        result = dict(comparison="modular", modulus=graph["bounds"]["modulus"],
                      terminal=False, cycles=args.cycles)
    print(json.dumps(dict(result, native_events=events, matched=True)))


if __name__ == "__main__":
    main()
