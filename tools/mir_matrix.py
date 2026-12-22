"""Cross all distinct worker pairs and compare MIR graphs to hand-written tables."""
from itertools import combinations
import json
from pathlib import Path

from rattlec.analyze import build
from rattlec.extract import explore
from rattlec.graph_mir import lower_mir
from rattlec.mir_analysis import analyze
from tools.check_graphs import LEFT, RIGHT, PAIRS, compare, source

EXTRA = {
    "flush": "X.store(0, Ordering::SeqCst); Y.store(0, Ordering::SeqCst);",
    "signal": "Y.fetch_add(1, Ordering::SeqCst); X.store(2, Ordering::SeqCst);",
    "transfer": "let old = Y.swap(0, Ordering::SeqCst); X.fetch_add(old, Ordering::SeqCst);",
    "mirror": "let old = X.load(Ordering::SeqCst); Y.store(old, Ordering::SeqCst);",
    "pulse": "loop { Y.fetch_add(1, Ordering::SeqCst); }",
}
MATRIX = tuple(combinations((*LEFT, *RIGHT, *EXTRA), 2))


def render(pair):
    header = source(PAIRS[0]).read_text().split("#[total]")[0]
    for name in pair:
        if name in EXTRA:
            body = f"fn {name}() {{ {EXTRA[name]} }}"
        else:
            path = source(next(p for p in PAIRS if name in p))
            body, = [s.strip() for s in path.read_text().split("#[total]")
                     if s.strip().startswith(f"fn {name}(")]
        header += "#[total]\n" + body + "\n\n"
    return header + ("#[total]\nfn main() -> u8 {\n"
                     f"    thread::join(|| {pair[0]}(), || {pair[1]}());\n    0\n}}\n")


def run(out: Path, root, binary):
    rows = []
    generated = out / "generated"
    generated.mkdir()
    for pair in MATRIX:
        name = "_".join(pair)
        work = out / name
        if pair not in PAIRS:
            path = generated / (name + ".rt")
            path.write_text(render(pair))
            build(path, work, root, binary)
        analysis = analyze(work / "crate.rtb")
        ir = lower_mir(analysis)
        for modulus in (2, 4, 8):
            graph = explore(ir, modulus=modulus)
            compare(pair, modulus, graph)
            rows.append(dict(program=name, modulus=modulus, states=len(graph["states"]),
                             edges=len(graph["edges"]), sha256=analysis["artifact_sha256"]))
    if len(rows) != 315:
        raise ValueError("expected 105 pairs at three bounds")
    (out / "matrix.json").write_text(json.dumps(rows, indent=2) + "\n")
    print(f"{len(rows)} MIR graphs matched the reference tables")
