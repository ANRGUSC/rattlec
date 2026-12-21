"""Time the two native build paths and record behavior on small, fixed programs."""
import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
from time import perf_counter

from rattlec.proof import run_proof, PIN

# Keep these CPU-only, fixed and free of memory operations on invalid inputs.
CASES = {
    "constant": "fn main() -> u8 { 7 }",
    "valid": Path("examples/increment.rt").read_text(),
    "precondition": """fn identity(n: u8) -> u8 requires { n < 10 } { n }
fn main() -> u8 { identity(11) }""",
    "postcondition": "fn main() -> u8 ensures { result ≡ 8 } { 7 }",
    "narrowing": "fn narrow(n: u32) -> u8 { n as u8 }\nfn main() -> u8 { narrow(300) }",
    "double_loan": Path("examples/borrow_error.rt").read_text(),
}
EXPECTED = {"valid": 0, "constant": 7}


def sample(src, out, mode):
    out.mkdir(parents=True, exist_ok=True)
    exe = out / "preview"
    start = perf_counter()
    if mode == "unproved":
        report = run_proof(src, out, unproved=True, timeout=120)
        if report["status"] == "unproved":
            exe = Path(report["binary"])
        else:
            return dict(status=report["status"], error=Path(report["log"]).read_text()[-1800:],
                        failure_kind=report.get("failure_kind"))
    else:
        build = subprocess.run([sys.executable, "-m", "rattlec", "build", src,
                                "--out-dir", out, "-o", exe], capture_output=True, text=True, timeout=120)
        if build.returncode:
            return dict(status="rejected" if build.returncode == 1 else "error", error=build.stderr[-1800:])
    elapsed = perf_counter() - start
    # Only run these fixed examples. Do not execute a negative borrowing case.
    if src.stem == "double_loan":
        return dict(status="unexpected_acceptance")
    proc = subprocess.run([exe], cwd=out, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=5)
    return dict(status="built", exit=proc.returncode, stderr=proc.stderr[:600],
                stdout=proc.stdout, ms=round(elapsed*1000, 2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--preview-only", action="store_true")
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--out", type=Path, default=Path("target/comparison.json"))
    a = p.parse_args()
    if a.repeats < 1:
        p.error("at least one timed repetition required")
    modes = ["preview"] if a.preview_only else ["unproved", "preview"]
    data = dict(pin=PIN, results={})
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, source in CASES.items():
            src = root / (name + ".rt")
            src.write_text(source + "\n")
            rows = data["results"][name] = {}
            for mode in modes:
                out = root / name / mode
                first = sample(src, out, mode)
                rows[mode] = first
                print(name, mode, json.dumps(first), flush=True)
                if name in EXPECTED:
                    if first.get("exit") != EXPECTED[name]:
                        failures.append((name, mode))
                        continue
                    timed = [sample(src, out, mode) for _ in range(a.repeats)]
                    if not all(s.get("exit") == EXPECTED[name] for s in timed):
                        failures.append((name, mode))
                        continue
                    first["samples_ms"] = [s["ms"] for s in timed]
                    first["median_ms"] = statistics.median(first["samples_ms"])
                    print(name, mode, "median ms", first["median_ms"], flush=True)
                elif name == "double_loan":
                    if not (first["status"] == "rejected" or
                            first.get("failure_kind") == "diagnostic"):
                        failures.append((name, mode))
                elif mode == "preview":
                    if "rattlec:" not in first.get("stderr", "") or first.get("exit", 0) >= 0:
                        failures.append((name, mode))
                elif first["status"] != "built" and first.get("failure_kind") != "diagnostic":
                    failures.append((name, mode))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(data, indent=2) + "\n")
    if failures:
        raise SystemExit(f"Comparison incomplete or unexpected behavior {failures}")


if __name__ == "__main__":
    main()
