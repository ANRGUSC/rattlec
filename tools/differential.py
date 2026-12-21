"""Compare Rattle previews with the pinned upstream compiler. Run only trusted inputs."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
import hashlib
import json
import os
import operator
import re
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

from tools.corpus import Case, builtins, stage, upstream

SUITES = tuple(f"S{i}" for i in range(1, 7))
FAIL = {"mismatch", "error", "timeout"}


def invoke(command, work, label, timeout):
    """Kill the entire process group on timeout, including rustc or a spawned worker."""
    stdout, stderr = (work / f"{label}.{suffix}" for suffix in ("stdout", "stderr"))
    with stdout.open("wb") as out, stderr.open("wb") as err:
        proc = subprocess.Popen(command, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                start_new_session=True, cwd=work if label != "build" else None)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            return None
    with stdout.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    with stderr.open("rb") as f:
        data = f.read(4096).lower()
    kind = "empty" if not data else "panic" if b"panic" in data else "other"
    return code, digest, kind


def compare(case: Case, work: Path, args) -> dict:
    row = {"suite": case.suite, "case": case.name, "artifacts": str(work)}

    def end(status, reason):
        return dict(row, status=status, reason=reason)

    try:
        source = stage(case, work)
        binary = work / "fast"
        check_only = case.negative
        cmd = [sys.executable, "-m", "rattlec"]
        cmd += ["check", source] if check_only else ["build", source, "-o", binary]
        fast = invoke(cmd, work, "build", args.timeout)
        if fast is None:
            return end("timeout", "fast compiler")
        row["fast_exit"] = fast[0]
        log = work / "build.stderr"
        stderr = log.read_bytes() if fast[0] and log.exists() else b""
        if fast[0] not in (0, 1) or any(
            msg in stderr for msg in (b"Traceback (most recent call last)", b"No module named rattlec")
        ):
            return end("error", "fast compiler failed")
        accepted = fast[0] == 0
        if case.suite == "S4" and isinstance(case.source, Path):
            # The official test harness builds these as fragments with extra dependencies.
            # Its checked-in diagnostic is a baseline, never a live oracle result.
            row["baseline"] = str(source.with_suffix(".stderr"))
            return end("mismatch" if accepted else "baseline", "upstream negative fixture")
        targets = {"fast": binary}
        if not args.fast_only:
            from rattlec.proof import run_proof
            original_target = (
                case.suite in ("S1", "S5") and isinstance(case.source, Path)
                and source.parent.parent.parent in (args.rattle_root / "tests/programs",
                                                    args.rattle_root / "tests/first_programs")
            )
            official = run_proof(source, work / "official", rattle_root=args.rattle_root,
                                 upstream_target=original_target,
                                 timeout=args.timeout, unproved=case.suite == "S2")
            row["official"] = official["status"]
            if official["status"] == "timeout":
                return end("timeout", "official compiler")
            if official["status"] == "failed" and official["failure_kind"] == "diagnostic":
                if accepted or not case.negative:
                    return end("mismatch", "unexpected official rejection" if not accepted
                               else "fast accepted an official rejection")
                return end("pass", "both rejected")
            expected = "unproved" if case.suite == "S2" else "proved"
            if official["status"] != expected or not official["binary"]:
                return end("error", "official build unavailable or inconclusive")
            if case.negative:
                return end("mismatch", "official accepted a negative fixture")
            targets["official"] = Path(official["binary"])
        if case.negative:
            return end("mismatch" if accepted else "smoke", "expected rejection")
        if not accepted:
            if case.suite == "S2" and not args.fast_only:
                return end("review", "fast rejected unproved input")
            return end("mismatch", "fast rejected a positive fixture")
        outcomes = {}
        row["runs"] = outcomes
        for label, path in targets.items():
            observed = set()
            for i in range(args.repeats if case.suite == "S5" else 1):
                run_dir = work / f"{label}-{i}"
                run_dir.mkdir()
                result = invoke([path], run_dir, "run", args.run_timeout)
                if result is None:
                    return end("timeout", f"{label} program")
                observed.add(result)
            outcomes[label] = sorted(observed)
        if any(code < 0 for observations in outcomes.values() for code, _, _ in observations):
            return end("error", "program terminated by signal")
        if "official" in outcomes and outcomes["fast"] != outcomes["official"]:
            if case.suite == "S2" and any(x[2] == "panic" for x in outcomes["fast"]):
                return end("review", "fast panic on unproved input")
            return end("mismatch", "different observable outcomes")
        if case.expected_exit is not None and any(
            code != case.expected_exit or stream != "empty" for code, _, stream in outcomes["fast"]
        ):
            return end("mismatch", "unexpected fixture result")
        return end("smoke" if args.fast_only else "pass", "expected behavior")
    except (OSError, ValueError) as exc:
        return end("error", str(exc))


def minimize(case, row, args, work):
    """Try semantics-preserving expression folds, then line deletion under one budget."""
    source = case.source
    attempts = 0

    def same_failure(candidate):
        nonlocal attempts
        attempts += 1
        with tempfile.TemporaryDirectory(dir=work) as tmp:
            trial = compare(replace(case, source=candidate), Path(tmp), args)
        return all(trial.get(key) == row.get(key)
                   for key in ("status", "reason", "fast_exit", "official"))

    ops = {"+": operator.add, "|": operator.or_, "^": operator.xor}
    while attempts < args.minimize:
        m = re.search(r"\((\d+) ([+|^]) (\d+)\)", source)
        if not m:
            break
        value = ops[m[2]](int(m[1]), int(m[3]))
        candidate = source[:m.start()] + str(value) + source[m.end():]
        if not same_failure(candidate):
            break
        source = candidate

    lines = source.splitlines(keepends=True)
    for i in range(len(lines) - 1, -1, -1):
        if attempts >= args.minimize or "fn main" in lines[i] or lines[i].strip() == "}":
            continue
        candidate = lines[:i] + lines[i + 1:]
        if same_failure("".join(candidate)):
            lines = candidate
    (work / "minimized.rt").write_text("".join(lines), encoding="utf-8")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suites", nargs="+", choices=SUITES, default=SUITES)
    p.add_argument("--rattle-root", type=Path, default=os.getenv("RATTLE_ROOT"))
    p.add_argument("--out", type=Path, default=Path("target/differential"))
    p.add_argument("--fast-only", action="store_true", help="built-in smoke tests without an oracle")
    p.add_argument("--timeout", type=float, default=600, help="seconds per compilation")
    p.add_argument("--run-timeout", type=float, default=5)
    p.add_argument("--repeats", type=int, default=10)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--fuzz", type=int, default=12)
    p.add_argument("--minimize", type=int, default=8, help="maximum deletion attempts per S6 mismatch")
    p.add_argument("--limit", type=int, help="maximum upstream cases per suite")
    args = p.parse_args(argv)
    if min(args.timeout, args.run_timeout, args.repeats, args.fuzz) <= 0 or args.minimize < 0:
        p.error("invalid budget")
    if args.limit is not None and args.limit < 1:
        p.error("--limit must be positive")
    if not args.fast_only:
        from rattlec.proof import PIN
        if not args.rattle_root:
            p.error("provide --rattle-root or use --fast-only for smoke tests")
        args.rattle_root = args.rattle_root.resolve()
        if (args.rattle_root / "rattle/MODULE.bazel").is_file():
            args.rattle_root /= "rattle"
        head = subprocess.run(["git", "-C", args.rattle_root, "rev-parse", "HEAD"],
                              capture_output=True, text=True)
        if head.returncode or head.stdout.strip() != PIN:
            p.error(f"expected the rattle/ directory of upstream checkout {PIN}")
    args.out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="run-", dir=args.out.resolve()))
    report = {"mode": "fast-only" if args.fast_only else "differential",
              "upstream": None if args.fast_only else PIN, "seed": args.seed,
              "repeats": args.repeats, "suites": {}}
    failed = False
    for suite in dict.fromkeys(args.suites):
        cases = list(builtins(suite, args.seed, args.fuzz))
        if not args.fast_only:
            corpus = list(upstream(args.rattle_root, suite))
            if suite in ("S1", "S2", "S4", "S5") and not corpus:
                p.error(f"missing upstream {suite} corpus under {args.rattle_root}")
            cases += corpus[:args.limit]
        rows = []
        for i, case in enumerate(cases):
            folder = work / f"{suite}-{i}"
            folder.mkdir()
            result = compare(case, folder, args)
            rows.append(result)
            if result["status"] in FAIL:
                failed = True
                print(suite, case.name, result["status"], result["reason"], flush=True)
                if suite == "S6" and result["status"] == "mismatch" and args.minimize:
                    minimize(case, result, args, folder)
        counts = Counter(r["status"] for r in rows)
        report["suites"][suite] = {"counts": counts, "cases": rows}
        print(suite, dict(counts), flush=True)
        (work / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(work / "report.json")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
