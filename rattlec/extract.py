"""Explore SeqCst interleavings from checked .rt source or upstream .rtb bodies."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from .atomic_ir import lower
from .cli import main as compile_preview


def explore(ir, *, names=None, modulus=4, limit=10000, source=None):
    workers = ir["threads"]
    names = list(names or [w["name"] for w in workers])
    if (len(names) != len(workers) or len(set(names)) != len(names)
            or not all(re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*", n) for n in names)):
        raise ValueError("give each worker a distinct identifier")
    if not 2 <= modulus <= 2**32 or limit < 1:
        raise ValueError("expected a modulus in 2..2^32 and positive state limit")
    variables = list(ir["initial"])
    graph = dict(initial=0, states=[], edges=[], threads=names, complete=True,
                 source=source, bounds=dict(modulus=modulus, state_limit=limit),
                 abstraction="AtomicU32 SeqCst. Values and additions modulo N. One shared operation per step.",
                 propositions=[p+"_"+w for w in names for p in ("req", "grant", "done")],
                 machines=ir)
    states = []
    ids = {}

    def value(expr, local, cmd):
        if isinstance(expr, int):
            return expr % modulus
        if isinstance(expr, str):
            if expr not in local:
                raise ValueError(f"undefined local {expr} at {cmd}")
            return local[expr]
        return sum(value(x, local, cmd) for x in expr["add"]) % modulus

    def resolve(worker, pc, local):
        # Fold local comparisons into the preceding shared step. Refuse
        # silent cycles rather than reporting a spurious worker return.
        seen = set()
        while pc != -1:
            cmd = worker["code"][pc]
            if cmd["op"] != "eq":
                break
            if pc in seen:
                raise ValueError("non-progressing local comparison loop")
            seen.add(pc)
            equal = value(cmd["expected"], local, cmd) == value(cmd["value"], local, cmd)
            pc = cmd["ok" if equal else "fail"]
        return pc

    def intern(shared, pcs, envs, last_success):
        pcs = [resolve(w, pc, env) for w, pc, env in zip(workers, pcs, envs)]
        key = (tuple(shared[k] for k in variables), tuple(pcs),
               tuple(tuple(sorted(env.items())) for env in envs), last_success)
        if key in ids:
            return ids[key]
        if len(states) == limit:
            graph.update(complete=False, reason="state limit")
            return None
        ids[key] = len(states)
        states.append((shared, pcs, envs))
        props = []
        for i, (name, pc) in enumerate(zip(names, pcs)):
            if pc == -1:
                props.append("done_" + name)
            elif workers[i]["code"][pc]["op"] == "cas":
                props.append("req_" + name)
            if i == last_success:
                props.append("grant_" + name)
        label = ", ".join(f"{k}={v}" for k,v in shared.items())
        label += "".join(f" | {n}@{pc} {env}" for n, pc, env in zip(names, pcs, envs))
        graph["states"].append(dict(label=label, props=props, shared=shared.copy()))
        return ids[key]

    intern({k:v % modulus for k,v in ir["initial"].items()},
           [w["entry"] for w in workers], [{} for _ in names], None)
    # Intern appends states to this breadth-first worklist.
    for index, (shared, pcs, locals_) in enumerate(states):
        for i, pc in enumerate(pcs):
            if pc == -1:
                continue
            cmd = workers[i]["code"][pc]
            op = cmd["op"]
            var = cmd.get("var")
            new, points, envs = shared.copy(), pcs.copy(), locals_.copy()
            local = envs[i] = envs[i].copy()

            success = None
            if op == "cas":
                ok = shared[var] == value(cmd["expected"], local, cmd)
                if ok:
                    new[var] = value(cmd["value"], local, cmd)
                    success = i
                points[i] = cmd["ok" if ok else "fail"]
                action = "acquire" if ok else "retry"
            else:
                points[i] = cmd["next"]
                action = op
                if op == "load" and "dest" in cmd:
                    local[cmd["dest"]] = shared[var]
                elif op in ("store", "swap"):
                    new[var] = value(cmd["value"], local, cmd)
                elif op == "fetch_add":
                    new[var] = (shared[var] + value(cmd["value"], local, cmd)) % modulus
                elif op not in ("skip", "load"):
                    raise ValueError(f"unsupported operation {op}")
                # A read-modify-write returns the pre-step value even when
                # another worker could run between this step and its next.
                if op in ("swap", "fetch_add") and "dest" in cmd:
                    local[cmd["dest"]] = shared[var]
            dest = intern(new, points, envs, success)
            if dest is None:
                return graph
            origin = {key: cmd[key] for key in ("line", "offset", "function") if key in cmd}
            graph["edges"].append({"from": index, "to": dest, "thread": names[i],
                                   "action": action + "_" + names[i], **origin})
    return graph


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("-o", "--output", type=Path, required=True)
    p.add_argument("--names", nargs="+")
    p.add_argument("--workers", nargs="+", help="explicit MIR worker functions, bypassing main")
    p.add_argument("--unproved", action="store_true",
                   help="validate source with upstream build --unproved before source extraction")
    p.add_argument("--invariant", action="append", default=[], help="predicate on shared words at every state")
    p.add_argument("--ensures", action="append", default=[], help="predicate when all workers return")
    p.add_argument("--modulus", type=int, default=4)
    p.add_argument("--limit", type=int, default=10000)
    a = p.parse_args(argv)
    if a.source.suffix not in (".rt", ".rtb") or a.source.resolve() == a.output.resolve():
        p.error("supply a single .rt or .rtb file and a separate JSON output")
    is_mir = a.source.suffix == ".rtb"
    if (is_mir and a.unproved) or (not is_mir and a.workers):
        p.error("--workers requires .rtb and --unproved requires .rt")
    try:
        if is_mir:
            from .mir_analysis import analyze
            from .graph_mir import lower_mir

            analysis = analyze(a.source)
            ir = lower_mir(analysis, a.workers)
        else:
            src = a.source.read_bytes()
            with tempfile.TemporaryDirectory() as temp:
                entry = Path(temp) / "input.rt"
                entry.write_bytes(src)
                cmd = ["build", str(entry), "--out-dir", str(Path(temp)/"out")]
                if a.unproved:
                    cmd.append("--unproved")
                rc = compile_preview(cmd)
                if rc:
                    return rc
            ir = lower(src.decode(), str(a.source))
        g = explore(ir, names=a.names, modulus=a.modulus, limit=a.limit, source=str(a.source))
        if is_mir:
            g.update(backend="upstream-mir", compiler=analysis["compiler"],
                     artifact_sha256=analysis["artifact_sha256"],
                     harness=a.workers or "main::join")
        else:
            g["source_sha256"] = hashlib.sha256(src).hexdigest()
        if a.invariant or a.ensures:
            from .state_contracts import annotate
            annotate(g, a.invariant, a.ensures)
        a.output.parent.mkdir(exist_ok=True, parents=True)
        a.output.write_text(json.dumps(g, indent=2) + "\n")
        print(f"{a.output}: {len(g['states'])} states, {len(g['edges'])} edges, complete={g['complete']}")
        return 0 if g["complete"] else 2
    except (ValueError, OSError) as err:
        p.error(str(err))


if __name__ == "__main__":
    raise SystemExit(main())
