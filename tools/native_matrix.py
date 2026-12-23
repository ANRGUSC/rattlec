"""Cross-check terminal schedules and depth-six prefixes for 105 pairs."""
from itertools import combinations
import json
from pathlib import Path
import sys

from rattlec.contract_map import validate_map
from rattlec.extract import explore
from rattlec.graph_mir import lower_mir
from rattlec.mir_analysis import analyze
from rattlec.replay import replay_many
from tools.mir_matrix import MATRIX

FIXED = tuple(pair for pair in MATRIX if set(pair).isdisjoint({"lock", "retry", "pulse", "churn"}))


def paths(graph):
    # Enumerate schedules independently of graph reachability to catch missing paths.
    result = []
    for first in combinations(range(4), 2):
        current = graph["initial"]
        trace = []
        for step in range(4):
            name = graph["threads"][0 if step in first else 1]
            index, = [i for i, edge in enumerate(graph["edges"])
                      if edge["from"] == current and edge["thread"] == name]
            current = graph["edges"][index]["to"]
            trace.append(index)
        result.append(trace)
    return result


def bounded(graph, depth=6):
    """Enumerate every terminal path and every still-running prefix up to depth."""
    outgoing = [[] for _ in graph["states"]]
    for i, edge in enumerate(graph["edges"]):
        outgoing[edge["from"]].append(i)
    groups = {False: [], True: []}

    def visit(state, trace):
        done = set(graph["states"][state]["props"])
        active = {t for t in graph["threads"] if "done_" + t not in done}
        if not active or len(trace) == depth:
            groups[bool(active)].append(trace)
            return
        edges = outgoing[state]
        if len(edges) != len(active) or {graph["edges"][i]["thread"] for i in edges} != active:
            raise ValueError("graph cutoff or missing schedule before requested depth")
        for i in edges:
            visit(graph["edges"][i]["to"], trace + [i])

    visit(graph["initial"], [])
    return groups


def check(root, pair):
    folder = root / "_".join(pair)
    source, artifact = folder / "source.rt", folder / "crate.rtb"
    validate_map(source, artifact, json.loads((folder / "contracts.json").read_text()))
    graph = explore(lower_mir(analyze(artifact)), modulus=2**32, limit=512)
    if graph["threads"] != list(pair):
        raise ValueError(f"wrong worker order for {pair}")
    graph["harness"] = "main::join"
    groups = bounded(graph)
    if pair in FIXED and sorted(groups[False]) != sorted(paths(graph)):
        raise ValueError("incomplete fixed-length schedule coverage")
    return {("prefix" if prefix else "terminal"):
            replay_many(source.read_text(), graph, traces, prefix=prefix)
            for prefix, traces in groups.items() if traces}


if __name__ == "__main__":
    root = Path(sys.argv[1])
    results = {"_".join(p): check(root, p) for p in MATRIX}
    if len(results) != 105:
        raise ValueError("expected 105 pairs")
    for kind, expected in (("terminal", 503), ("prefix", 725)):
        count = sum(len(row.get(kind, [])) for row in results.values())
        if count != expected:
            raise ValueError(f"expected {expected} {kind} schedules, got {count}")
        print(f"{count} native {kind} schedules matched across {len(results)} pairs")
    (root / "native-matrix.json").write_text(json.dumps(results, indent=2) + "\n")
