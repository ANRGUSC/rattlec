"""Audit each extracted graph against handwritten worker transition tables.

The reference side never reads the source, the extracted IR or its PC numbering.
A state stores the two counters, each worker's stage and saved word, and the
last successful CAS (a one-step pulse). Compare via the rooted scheduler traces.
"""
from collections import deque
from itertools import product
from pathlib import Path

from rattlec.atomic_ir import lower
from rattlec.extract import explore


ROOT = Path(__file__).resolve().parents[1] / "examples" / "interleavings"
LEFT = ("ticket", "split", "retry", "lock", "publish")
RIGHT = ("reset", "pair", "claim", "copy", "churn")
PAIRS = tuple(product(LEFT, RIGHT))
START = (0, 0, (0, None), (0, None), None)


def step(worker, stage, saved, x, y):
    """Return action, new X, new Y, next stage (-1 on return) and saved word."""
    if worker == "ticket":
        if stage == 0:
            return "fetch_add", x + 1, y, 1, x
        return "store", x, saved, -1, saved
    if worker == "split":
        if stage == 0:
            return "load", x, y, 1, x
        return "store", saved + 1, y, -1, saved
    if worker == "retry":
        if stage == 0:
            return "load", x, y, 1, x
        if x == saved:
            return "acquire", x + 1, y, -1, saved
        return "retry", x, y, 0, saved
    if worker == "lock":
        if stage == 0:
            if x == 0:
                return "acquire", 1, y, 1, None
            return "retry", x, y, 0, None
        if stage == 1:
            return "fetch_add", x, y + 1, 2, None
        return "store", 0, y, -1, None
    if worker == "publish":
        if stage == 0:
            return "store", x, 2, 1, None
        return "store", 1, y, -1, None
    if worker == "reset":
        if stage == 0:
            return "swap", 0, y, 1, x
        return "fetch_add", x, y + saved, -1, saved
    if worker == "pair":
        return "fetch_add", x + 1, y, 1 if stage == 0 else -1, None
    if worker == "claim":
        if stage == 0:
            if x == 1:
                return "acquire", 0, y, 1, None
            return "retry", x, y, 2, None
        return "store", x, 3 if stage == 1 else 1, -1, None
    if worker == "copy":
        if stage == 0:
            return "load", x, y, 1, y
        return "store", saved, y, -1, saved
    if worker == "churn":
        return "fetch_add", x + 1, y, 0, None
    if worker == "flush":
        return ("store", 0, y, 1, None) if stage == 0 else ("store", x, 0, -1, None)
    if worker == "signal":
        return ("fetch_add", x, y + 1, 1, None) if stage == 0 else ("store", 2, y, -1, None)
    if worker == "transfer":
        return ("swap", x, 0, 1, y) if stage == 0 else ("fetch_add", x + saved, y, -1, saved)
    if worker == "mirror":
        return ("load", x, y, 1, x) if stage == 0 else ("store", x, saved, -1, saved)
    if worker == "pulse":
        return "fetch_add", x, y + 1, 0, None
    raise ValueError(worker)


def reference(pair, state, modulus):
    x, y, left, right, pulse = state
    props = set()
    if pulse is not None:
        props.add("grant_" + pulse)
    outgoing = {}
    for i, (name, (stage, saved)) in enumerate(zip(pair, (left, right))):
        if stage == -1:
            props.add("done_" + name)
            continue
        action, u, v, target, local = step(name, stage, saved, x, y)
        if action in ("acquire", "retry"):
            props.add("req_" + name)
        workers = [left, right]
        workers[i] = (target, local)
        dest = (u % modulus, v % modulus, *workers,
                name if action == "acquire" else None)
        outgoing[name] = (action + "_" + name, dest)
    return props, outgoing


def require(condition, context):
    if not condition:
        raise AssertionError(context)


def compare(pair, modulus, graph):
    """Walk both graphs in lockstep, enforcing a bijection including cycles."""
    require(graph["complete"] and graph["threads"] == list(pair), pair)
    nodes = graph["states"]
    edges = [{} for _ in nodes]
    for edge in graph["edges"]:
        a, b, worker = edge["from"], edge["to"], edge["thread"]
        require(0 <= a < len(nodes) and 0 <= b < len(nodes), edge)
        require(worker not in edges[a], ("duplicate transition", edge))
        edges[a][worker] = (edge["action"], b)

    root = graph["initial"]
    require(0 <= root < len(nodes), root)
    seen = {START: root}
    reverse = {root: START}
    pending = deque([START])
    while pending:
        state = pending.popleft()
        idx = seen[state]
        props, expected = reference(pair, state, modulus)
        node = nodes[idx]
        require(node["label"].split(" | ")[0] == f"X={state[0]}, Y={state[1]}",
                ("shared words", state, node))
        require(set(node["props"]) == props, ("propositions", state, node, props))
        require(edges[idx].keys() == expected.keys(), ("enabled workers", state))
        for worker, (action, target) in expected.items():
            actual, dest = edges[idx][worker]
            require(action == actual, ("action", state, action, actual))
            if target in seen:
                require(seen[target] == dest, ("wrong destination", state, target))
            else:
                require(dest not in reverse, ("merged states", state, target))
                seen[target] = dest
                reverse[dest] = target
                pending.append(target)
    require(len(seen) == len(nodes), ("unreachable states", len(seen), len(nodes)))


def source(pair):
    return ROOT / ("_".join(pair) + ".rt")


def check(pair, modulus):
    path = source(pair)
    graph = explore(lower(path.read_text(), str(path)), modulus=modulus)
    compare(pair, modulus, graph)
    return len(graph["states"]), len(graph["edges"])


if __name__ == "__main__":
    print("model,modulus,states,edges")
    for pair, modulus in product(PAIRS, (2, 4, 8)):
        print(source(pair).stem, modulus, *check(pair, modulus), sep=",")
