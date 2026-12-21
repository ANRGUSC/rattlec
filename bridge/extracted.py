"""Use the upstream Python frontend directly on extracted Rattle graph JSON."""
import json
from pathlib import Path


def model(graph):
    import stateright as sr
    if graph.get("complete") is not True:
        raise ValueError("incomplete extraction, no verdict")
    n = len(graph["states"])
    if not 0 <= graph["initial"] < n:
        raise ValueError("invalid initial state")
    rows = [[] for _ in range(n)]
    for i, e in enumerate(graph["edges"]):
        if not (0 <= e["from"] < n and 0 <= e["to"] < n and e["thread"] in graph["threads"]):
            raise ValueError("invalid transition")
        # A unique slot distinguishes identically named actions from different sites.
        rows[e["from"]].append((str(i), e["to"]))
    return sr.Model([graph["initial"]], rows.__getitem__)


def query(graph, *, goal, request=None, fair="strong", strong_actions=()):
    import stateright as sr

    def atom(name):
        if name not in graph["propositions"]:
            raise ValueError(f"unknown proposition {name}")
        return sr.atom(name, lambda s: name in graph["states"][s]["props"])

    def transition(field, name):
        return sr.step(f"{field}_{name}", lambda s, a, t: bool(a) and graph["edges"][int(a)][field] == name)

    if fair not in ("strong", "weak", "none"):
        raise ValueError("unknown fairness")
    classes = []
    if fair != "none":
        schedule = sr.strong if fair == "strong" else sr.weak
        classes.extend(schedule(transition("thread", w)) for w in graph["threads"])
    for a in strong_actions:
        if not any(e["action"] == a for e in graph["edges"]):
            raise ValueError(f"unknown action {a}")
        classes.append(sr.strong(transition("action", a)))
    formula = atom(request).leads_to(atom(goal)) if request else atom(goal).eventually()
    return sr.ltl("progress", formula, *classes)


def cross_check(folder):
    """Compare the stateright/1 controller with direct temporal::Graph calls."""
    paths = sorted(Path(folder).glob("*.report.json"))
    if not paths:
        raise ValueError("generate the demo graphs first")
    for path in paths:
        meta = json.loads(path.read_text())
        g = json.loads(path.with_name(path.name.replace(".report.json", ".json")).read_text())
        if not g["complete"]:
            if meta["verdict"] != "Inconclusive":
                raise ValueError("cutoff received a conclusive verdict")
            print(path.stem, "incomplete graph excluded")
            continue
        m = model(g)
        q = query(g, goal=meta["goal"], request=meta["request"],
                  fair=meta["fair"], strong_actions=meta["strong_actions"])
        report = m.check(q, backend="stateright-tl", mode="Terminal", timeout=30)
        r, = report.results
        if r.verdict != meta["verdict"]:
            raise ValueError(f"{path}: frontend {r.verdict}, direct {meta['verdict']}")
        if r.verdict == "Violated":
            if not r.trace or not r.trace.cycle:
                raise ValueError("violation without a lasso")
            m.replay(r.trace, report.mode)
        print(path.stem, "frontend agrees", r.verdict)


if __name__ == "__main__":
    cross_check("target/demos")
