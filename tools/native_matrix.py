"""Replay every ordered schedule for workers with two atomic operations each."""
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


def check(root, pair):
    folder = root / "_".join(pair)
    source, artifact = folder / "source.rt", folder / "crate.rtb"
    validate_map(source, artifact, json.loads((folder / "contracts.json").read_text()))
    graph = explore(lower_mir(analyze(artifact)), modulus=2**32)
    if graph["threads"] != list(pair):
        raise ValueError(f"wrong worker order for {pair}")
    graph["harness"] = "main::join"
    return replay_many(source.read_text(), graph, paths(graph))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    results = {"_".join(p): check(root, p) for p in FIXED}
    count = sum(map(len, results.values()))
    if len(results) != 55 or count != 330:
        raise ValueError("expected 55 pairs and 330 schedules")
    print(f"{count} native schedules matched across {len(results)} pairs")
    (root / "native-matrix.json").write_text(json.dumps(results, indent=2) + "\n")
