"""Export Rattle bodies as typed, intraprocedural control-flow graphs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from .mir_codec import MirError, decode
from .proof import PIN


def graph(function):
    """Flatten structured MIR, resolving each Exit in its lexical scope.

    A body's continuation is the next statement at the enclosing level.
    Only Block and Loop contribute to the depth consumed by Exit.
    """
    function = function.copy()
    entry = function.pop("entry")
    nodes = []

    def sequence(body, continuation, exits, resumable):
        dest = continuation
        for stmt in reversed(body):
            kind = stmt["kind"]
            offset = stmt["offset"]
            args = stmt["args"].copy()
            targets = [dest]
            callee = None
            if kind in ("Return", "Abort", "Unreachable"):
                targets = []
            elif kind == "Call":
                if args[1]["kind"] == "Function":
                    callee = args[1]["args"][0]
            elif kind == "Exit":
                if args[0] >= len(exits):
                    raise MirError(f"MIR byte {offset}: invalid Exit depth")
                targets = [exits[args[0]]]
            elif kind in ("Block", "Loop"):
                after = offset if kind == "Loop" else dest
                targets = [sequence(args.pop(), after, [after, *exits], resumable)]
            elif kind in ("WithStorage", "WithWitness"):
                targets = [sequence(args.pop(), dest, exits, False)]
            elif kind == "Cond":
                targets = [sequence(branch, dest, exits, resumable) for branch in args[1:]]
                args = args[:1]
            elif kind == "Switch":
                operand, arms, default = args
                targets = [sequence(arm["body"], dest, exits, resumable) for arm in arms]
                targets.append(sequence(default, dest, exits, resumable))
                args = [operand, [arm["keys"] for arm in arms]]
            elif kind == "Label" and not resumable:
                raise MirError(f"MIR byte {offset}: label in non-resumable scope")
            nodes.append(dict(kind=kind, args=args, offset=offset, callee=callee,
                              successors=targets))
            dest = offset
        return dest

    start = sequence(function.pop("body"), None, [], True)
    nodes.sort(key=lambda node: node["offset"])
    if function["has_body"] and entry["kind"] == "Resume":
        # The interpreter jumps to the first matching label, aborting on
        # missing/out-of-range tags. The dispatcher is a synthetic CFG node.
        labels = {}
        for node in nodes:
            if node["kind"] == "Label" and node["args"][0] < entry["args"][2]:
                labels.setdefault(node["args"][0], node["offset"])
        start = -1
        nodes.insert(0, dict(kind="Resume", args=entry["args"], labels=list(labels),
                             successors=list(labels.values()), offset=start, callee=None))
    # Make a missing return an explicit interpreter fault. In particular,
    # dropping the target could change the position of a Cond or Switch arm.
    if function["has_body"] and (start is None or any(None in n["successors"] for n in nodes)):
        nodes.append(dict(kind="MissingReturn", args=[], offset=None, callee=None, successors=[]))
    ids = {node["offset"]: i for i, node in enumerate(nodes)}
    for node in nodes:
        node["id"] = ids[node["offset"]]
        node["successors"] = [ids[target] for target in node["successors"]]
    return dict(**function, entry=ids.get(start), nodes=nodes)


def analyze(path: Path) -> dict:
    data = Path(path).read_bytes()
    try:
        report = decode(data)
        for table in ("functions", "linked"):
            report[table] = [graph(item) for item in report[table]]
    except RecursionError as exc:
        raise MirError("MIR nesting exceeds decoder limit") from exc
    report.update(schema=1, backend="upstream-mir", format_pin=PIN,
                  artifact_sha256=sha256(data).hexdigest(), verified=False)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = analyze(args.artifact)
        rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf8") as out:
                out.write(rendered)
        else:
            print(rendered, end="")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
