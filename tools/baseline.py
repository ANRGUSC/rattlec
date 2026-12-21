"""Measure the same source with the pinned unproved CLI and with rattlec.

Never execute an invalid borrow or one of the intentional upstream panic cases.
Each positive build gets a fresh output path. Library preparation is excluded.
"""
from collections import Counter
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time

from fixtures.compatibility import cases
from rattlec.proof import PIN, _plan, _toolchain


def run(root, binary, case, work, preview):
    source = work / case.name
    source.write_text(case.source)
    exe = work / "preview"
    if preview:
        cmd = [sys.executable, "-m", "rattlec", "build", source, "--out-dir", work/"build", "-o", exe]
        cwd = Path.cwd()
    else:
        cmd, cwd, exe = _plan(root, binary, source, None, source.stem, True, work, False)
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=120)
    row = dict(ms=round(1000 * (time.perf_counter()-start), 2))
    if proc.returncode:
        row.update(status="rejected" if proc.returncode == 1 else "error", error=proc.stderr[:800])
    elif case.error:
        row.update(status="accepted_invalid")
    elif case.panic:
        row.update(status="built_only")
    else:
        child = subprocess.run([exe], cwd=work, text=True, capture_output=True, timeout=10,
                               stdin=subprocess.DEVNULL)
        ok = (child.returncode == case.exit_code and child.stdout == case.stdout and not child.stderr)
        row.update(status="matched" if ok else "mismatch", exit=child.returncode)
        if not ok:
            row.update(stdout=child.stdout[:500], stderr=child.stderr[:500])
    return row


def main():
    root, binary = _toolchain(None, None)
    inputs = [c for c in cases() if c.group != "diverse"]
    rows = []
    for i, case in enumerate(inputs):
        row = {"group": case.group, "name": case.name}
        for preview in (i % 2 == 0, i % 2 != 0):
            with tempfile.TemporaryDirectory() as tmp:
                row["preview" if preview else "unproved"] = run(root, binary, case, Path(tmp), preview)
        print(json.dumps(row), flush=True)
        rows.append(row)
    matched = [r for r in rows if r["unproved"]["status"] == r["preview"]["status"] == "matched"]
    for mode in ("unproved", "preview"):
        print(mode, Counter(r[mode]["status"] for r in rows))
        if matched:
            print(mode, len(matched), "matched pairs, median ms", median(r[mode]["ms"] for r in matched))
    out = Path("target/baseline.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(dict(pin=PIN, rows=rows), indent=2) + "\n")
    if any(r[m]["status"] in {"error", "accepted_invalid", "mismatch"} for r in rows
           for m in ("preview", "unproved")) or not matched:
        raise SystemExit("Review baseline discrepancies")


if __name__ == "__main__":
    main()
