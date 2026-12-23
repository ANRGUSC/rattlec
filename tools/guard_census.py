"""Compare static contract classification on the original eligible entry files."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from rattlec import frontend
from rattlec.proof import PIN


TABLE = Path(__file__).resolve().parents[1] / "docs/inventory-7304518.tsv"
KINDS = {"requires", "ensures", "invariant", "requires*", "ensures*", "spec",
         "always", "total_if", "panics_only_if", "canceled"}


def revision(root):
    return subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()


def census(root, paths):
    files = {}
    counts = Counter()
    errors = {}
    for path in paths:
        source = root / path
        if not source.resolve().is_relative_to(root):
            raise ValueError(f"external entry {path}")
        data = source.read_bytes()
        rows = []
        files[path] = dict(sha256=sha256(data).hexdigest(), clauses=rows)
        try:
            _, notes = frontend.erase(data.decode(), path)
        except ValueError as error:
            errors[path] = str(error)
            continue
        for note in notes:
            if note["kind"] in KINDS:
                counts[note["kind"], note["status"]] += 1
                rows.append(note)
    return dict(files=files, errors=errors, entries=len(files),
                with_runtime=sum(any(n["status"] == "runtime" for n in f["clauses"])
                                 for f in files.values()),
                counts={k: {s: counts[k, s] for s in ("runtime", "proof-only")}
                        for k in sorted({kind for kind, _ in counts})})


def compare(old, new):
    def hashes(report):
        return {path: f["sha256"] for path, f in report["files"].items()}

    if hashes(old) != hashes(new):
        raise ValueError("different source paths or contents")

    def clauses(report, runtime_only):
        return Counter((path, n["line"], n["kind"], n.get("function", ""), n.get("name", ""), n["text"])
                       for path, f in report["files"].items() for n in f["clauses"]
                       if not runtime_only or n["status"] == "runtime")

    before, after = clauses(old, True), clauses(new, True)
    all_before, all_after = clauses(old, False), clauses(new, False)
    return dict(gained=sorted((after - before).elements()), lost=sorted((before - after).elements()),
                disappeared=sorted((all_before - all_after).elements()),
                new_errors=sorted(new["errors"].keys() - old["errors"].keys()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    if revision(root) != PIN:
        parser.error(f"expected Rattle revision {PIN}")
    with TABLE.open() as stream:
        paths = [r["path"] for r in csv.DictReader(stream, delimiter="\t")
                 if not r["status"].startswith("official_")]
    if len(set(paths)) != 463 or len(paths) != 463:
        parser.error("unexpected eligible entry list")
    report = census(root, paths)
    report.update(upstream=PIN, compiler=revision(Path(frontend.__file__).parent))
    if args.compare:
        report["comparison"] = compare(json.loads(args.compare.read_text()), report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
