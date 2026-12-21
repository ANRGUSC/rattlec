"""Cross-check distinct S6 expressions in shared crates. See docs/batched.md."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from rattlec.proof import PIN, _plan, _toolchain
from tools.corpus import generated

HEADER = """use std::thread;

fn keep<'a>(a: &'a u8) -> &'a u8 { a }
fn scalar(x: u8) -> u8 { x }
fn borrowed(x: u8) -> u8 { *keep(&x) }
fn joined(x: u8) -> u8 {
    let (a, _) = thread::join(|| x, || 0u8);
    a
}
fn show(id: u32, value: u8) {
    println!("{id} {value}");
}
fn main() {
"""


def sample(seed, count):
    """Drop repeated expression strings, including trivial single literals."""
    seen = set()
    for case in generated(seed, count * 10):
        expr = re.search(r"let value: u8 = (.*);", case.source)[1]
        if expr in seen:
            continue
        i = len(seen)
        seen.add(expr)
        yield dict(id=i, expr=expr, expected=case.expected_exit,
                   context=("scalar", "borrowed", "joined")[i % 3])
        if len(seen) == count:
            return
    raise ValueError("S6 sampling budget exhausted")


def source(rows):
    return HEADER + "".join(
        f"    show({r['id']}, {r['context']}({r['expr']}));\n"
        for r in rows) + "}\n"


def compare(rows, stdout):
    lines = stdout.splitlines()
    if len(lines) != len(rows):
        raise ValueError(f"got {len(lines)} lines for {len(rows)} cases")
    return [dict(row, actual=line) for row, line in zip(rows, lines)
            if line != f"{row['id']} {row['expected']}"]


def execute(cmd, cwd, timeout):
    proc = subprocess.run(cmd, cwd=cwd, timeout=timeout, capture_output=True,
                          text=True, stdin=subprocess.DEVNULL)
    if proc.returncode or (timeout == 30 and proc.stderr):
        raise RuntimeError(f"exit {proc.returncode}: {proc.stderr[-1600:]}")
    return proc.stdout


def check(toolchain, src, work, mode):
    if mode == "unproved":
        cmd, cwd, exe = _plan(*toolchain, src, None, "batch", True, work, False)
    else:
        exe = work / "preview"
        cmd = [sys.executable, "-m", "rattlec", "build", src,
               "--out-dir", work / "build", "-o", exe]
        cwd = Path.cwd()
    execute(cmd, cwd, 120)
    return execute([exe], work, 30)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--seed", type=int, default=7919)
    p.add_argument("--count", type=int, default=10000)
    p.add_argument("--batch", type=int, default=200)
    p.add_argument("--out", type=Path, default=Path("target/batched"))
    args = p.parse_args()
    if min(args.batch, args.count) < 1:
        p.error("count and batch must be positive")
    toolchain = _toolchain(None, None)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    rows = list(sample(args.seed, args.count))
    (out / "cases.json").write_text(json.dumps(rows, indent=2))
    report = dict(pin=PIN, seed=args.seed, requested=args.count, batch=args.batch,
                  contexts=Counter(r["context"] for r in rows), matched=0, batches=[])
    for start in range(0, args.count, args.batch):
        group = rows[start:start + args.batch]
        code = source(group)
        result = dict(start=start, count=len(group), sha256=sha256(code.encode()).hexdigest())
        failed = set()
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src = work / "batch.rt"
            src.write_text(code)
            for mode in ("unproved", "preview"):
                try:
                    stdout = check(toolchain, src, work, mode)
                    mismatches = compare(group, stdout)
                    failed.update(r["id"] for r in mismatches)
                    result[mode] = dict(mismatches=mismatches,
                                        output_sha256=sha256(stdout.encode()).hexdigest())
                except (RuntimeError, OSError, subprocess.TimeoutExpired, ValueError) as e:
                    result[mode] = dict(error=str(e))
                    failed.update(r["id"] for r in group)
        if failed:
            (out / f"failed-{start}.rt").write_text(code)
        result["matched"] = len(group) - len(failed)
        report["matched"] += result["matched"]
        report["batches"].append(result)
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(start, result["matched"], "matched of", len(group), flush=True)
        if start == 0 and any("error" in result[m] for m in ("unproved", "preview")):
            print(result)
            raise SystemExit("First batch failed. Aborting before further builds.")
    print(report["matched"], "matched of", args.count, report["contexts"])
    if report["matched"] != args.count:
        raise SystemExit("Differential campaign failed")


if __name__ == "__main__":
    main()
