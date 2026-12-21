"""Native fast-path regressions against frozen source and expected results."""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
UPSTREAM = HERE / "upstream"
DIVERSE = HERE / "diverse"


@dataclass(frozen=True)
class Case:
    group: str
    name: str
    source: str
    stdout: str = ""
    exit_code: int = 0
    panic: str = ""
    error: str = ""


def diverse_driver():
    """Compile the six source files together with a single concrete test driver."""
    with (DIVERSE / "vectors.tsv").open() as f:
        rows = csv.reader(f, delimiter="\t")
        vectors = [tuple(map(int, v.split(","))) for v in next(rows)[1:]]
        outputs = {name: list(map(int, values)) for name, *values in rows}
    source = "\n".join(p.read_text() for p in sorted(DIVERSE.glob("*.rt")))
    functions = re.findall(r"pub fn app_(\w+)\(([^)]*)\)", source)
    if len(vectors) != 16 or len(functions) != 100 or set(outputs) != {k for k, _ in functions}:
        raise ValueError("expected 100 functions with 16 vectors each")
    driver = ["fn main() {"]
    for name, params in functions:
        count = params.count(":")
        # Annotate every vector so the literals are resolved as u32, including
        # high-bit words in slots unused by one- and two-argument functions.
        driver.append("    for (x, y, z, expected) in [")
        for vector, expected in zip(vectors, outputs[name], strict=True):
            words = ", ".join(f"{n}u32" for n in (*vector, expected))
            driver.append(f"        ({words}),")
        args = ", ".join(("x", "y", "z")[:count])
        driver.append("    ] {")
        driver.append(f'        assert_eq!(app_{name}({args}), expected, "{name}({args}) = {{:?}}", (x, y, z));')
        driver.append("    }")
    driver.append('    println!("1600 comparisons passed");\n}')
    return source + "\n" + "\n".join(driver) + "\n"


def cases():
    first = json.loads((UPSTREAM / "first_programs.json").read_text())
    for name, data in first.items():
        yield Case("first_programs", name + ".rt", data["source"], data["stdout"],
                   panic="panicked" if data["panic"] else "")
    for name, status, stdout in [
        ("hello.rt", 0, "hello\n"), ("importing.rt", 42, ""),
        ("never.rt", 7, ""), ("triples.rt", 7, ""),
        ("frugal.rt", 42, ""), ("forks.rt", 3, ""), ("macros.rt", 20, ""),
        ("mutex.rs", 0, "200\n201\n[1, 2]\n"),
    ]:
        yield Case("programs", name, (UPSTREAM / name).read_text(), stdout, status)
    for name, diagnostic in [
        ("moved_where.rt", "E0382"), ("downcasts.rs", "E0499"), ("iteration.rt", "E0277"),
    ]:
        source = (UPSTREAM / "errors" / name).read_text()
        yield Case("errors", name, source + "\nfn main() {}\n", error=diagnostic)
    yield Case("diverse", "embedded.rt", diverse_driver(), "1600 comparisons passed\n")


def classify(case, root):
    """Return a short outcome and diagnostic. An unrelated error never passes."""
    source, binary = root / case.name, root / "program"
    source.write_text(case.source)
    try:
        built = subprocess.run(
            [sys.executable, "-m", "rattlec", "build", source, "--out-dir", root / "out", "-o", binary],
            cwd=HERE.parent, capture_output=True, text=True, timeout=90,
        )
    except subprocess.TimeoutExpired:
        return "compile_timeout", ""
    if built.returncode:
        log = built.stdout + built.stderr
        if "Traceback (most recent call last)" in log or "internal compiler error" in log:
            return "compiler_crash", log
        if built.returncode == 2:
            return "compiler_unavailable_or_error", log
        if case.error:
            return ("pass", "") if case.error in log else ("wrong_rejection", log)
        return "compile_failure", log
    if case.error:
        return "unexpected_acceptance", f"expected {case.error}"
    try:
        ran = subprocess.run([binary], cwd=root, capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        return "run_timeout", ""
    except OSError as exc:
        return "cannot_execute", str(exc)
    if case.panic:
        if ran.returncode == 0 or case.panic not in ran.stderr:
            return "expected_panic_missing", f"exit {ran.returncode}\n{ran.stderr}"
    elif ran.returncode != case.exit_code:
        return "unexpected_exit", f"expected {case.exit_code}, got {ran.returncode}\n{ran.stderr}"
    elif ran.stderr:
        return "unexpected_stderr", ran.stderr
    if ran.stdout != case.stdout:
        return "stdout_mismatch", f"expected {case.stdout!r}\nactual {ran.stdout!r}"
    return "pass", ""


def run_case(case):
    with tempfile.TemporaryDirectory(prefix="rattlec-corpus-") as workspace:
        return classify(case, Path(workspace))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--output", type=Path, help="save a JSON report")
    args = parser.parse_args()
    all_cases = list(cases())
    report = {}
    failures = 0
    for group in dict.fromkeys(case.group for case in all_cases):
        outcomes = {}
        counts = Counter()
        for case in all_cases:
            if case.group != group:
                continue
            status, diagnostic = run_case(case)
            counts[status] += 1
            outcomes[case.name] = {"status": status, "detail": diagnostic}
            print(f"{group}/{case.name}  {status}", flush=True)
            if status != "pass":
                failures += 1
                print(diagnostic, file=sys.stderr)
        report[group] = {"counts": counts, "cases": outcomes}
        print(f"{group}  {counts['pass']}/{len(outcomes)} passed")
    if args.output:
        args.output.write_text(json.dumps(report, indent=2) + "\n")
    return int(failures > 0)


if __name__ == "__main__":
    sys.exit(main())
