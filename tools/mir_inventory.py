"""Measure native compatibility with an explicit staged MIR backend on compile rejection."""
import csv
import json
import sys
import tempfile
from collections import Counter
from pathlib import Path
from rattlec.mir import compile_mir
from rattlec.proof import _toolchain, _plan, PIN
from tools.inventory import invoke, inventory, outcome


def frozen():
    with Path("docs/inventory-7304518.tsv").open() as stream:
        return [r["path"] for r in csv.DictReader(stream, delimiter="\t")
                if not r["status"].startswith("official_")]


def measure(root, binary, path, work):
    source = root / path
    exe = work / "native"
    build = invoke([sys.executable, "-m", "rattlec", "build", source, "--compatibility",
                    "--out-dir", work / "output", "-o", exe], Path.cwd(), 60, compile_step=True)
    row = dict(path=path, native=build, backend="native")
    if build.get("exit") == 1 and "Traceback (" not in build["stderr"]:
        row["backend"] = "mir"
        try:
            exe = compile_mir(root, binary, source, work / "mir")
            build = dict(exit=0, stderr="")
        except ValueError as exc:
            build = dict(exit=1, stderr=str(exc))
        row["mir"] = json.loads((work / "mir/report.json").read_text())
    row["preview"] = build
    if build.get("exit") == 0:
        d = work / "run"
        d.mkdir()
        build["run"] = invoke([exe], d, 4)
    ref = work / "reference"
    ref.mkdir()
    cmd, cwd, official = _plan(root, binary, source, None, "rattle_preview", True, ref, False)
    result = row["official"] = invoke(cmd, cwd, 60, compile_step=True)
    if result.get("exit") == 0 and official.is_file():
        d = ref / "run"
        d.mkdir()
        result["run"] = invoke([official], d, 4)
    row["status"] = outcome(row)
    return row


def main():
    root, binary = _toolchain(None, None)
    paths = frozen()
    assert len(set(paths)) == len(paths) == 463
    tracked = {r["path"] for r in inventory(root) if r["kind"] == "entry"}
    assert set(paths) <= tracked
    rows = []
    dest = Path("target/mir-inventory.json")
    dest.parent.mkdir(exist_ok=True)
    try:
        for path in paths:
            with tempfile.TemporaryDirectory() as tmp:
                row = measure(root, binary, path, Path(tmp))
            rows.append(row)
            print(row["backend"], row["status"], path, flush=True)
    finally:
        counts = {b: dict(Counter(r["status"] for r in rows if r["backend"] == b))
                  for b in ("native", "mir")}
        matches = sum(c.get("match", 0) for c in counts.values())
        summary = dict(pin=PIN, total=len(paths), measured=len(rows), matches=matches,
                       percent=round(100*matches/len(paths), 2), counts=counts)
        dest.write_text(json.dumps(dict(summary=summary, files=rows), indent=2))
        print(json.dumps(summary), flush=True)
    if matches < 440:
        raise SystemExit("Below 440/463")


if __name__ == "__main__":
    main()
