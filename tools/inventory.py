"""Inventory the pinned Rattle tests. Run --measure only on a disposable VM."""
import argparse
import csv
from collections import Counter
import hashlib
import json
import os
import re
import signal
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile

from rattlec.proof import PIN, _plan, _toolchain


def classify(path):
    p = PurePosixPath(path)
    if not p.parts or not (p.parts[0] in {"examples", "tests"} or
                           (p.parts[0] == "library" and "tests" in p.parts)):
        return None
    if p.suffix not in {".rt", ".rs", ".antt"}:
        return None
    if p.parts[:2] == ("tests", "errors"):
        return "negative"
    if p.name in {"main.rt", "main.rs"}:
        return "entry"
    return "other"


def inventory(root):
    def git(*cmd):
        return subprocess.check_output(["git", "-C", root, *cmd])
    if git("rev-parse", "HEAD").decode().strip() != PIN:
        raise ValueError(f"Expected upstream revision {PIN}")
    files = set(git("ls-files", "-z").decode().split("\0"))
    rows = []
    for name in sorted(files):
        kind = classify(name)
        if kind:
            src = root / name
            if not src.resolve().is_relative_to(root):
                raise ValueError(f"Unexpected linked source {src}")
            target = src.resolve().relative_to(root).as_posix()
            if target not in files:
                raise ValueError(f"Untracked source target {target}")
            rows.append(dict(path=name, kind=kind, target=target,
                             sha256=hashlib.sha256(src.read_bytes()).hexdigest()))
    if not any(row["kind"] == "entry" for row in rows):
        raise ValueError("No upstream entries in workspace")
    return rows


def diagnostic(stream):
    """Find the first rustc error even behind lengthy proof-only notes."""
    stream.seek(0)
    fallback = ""
    while line := stream.readline(16384):
        line = line.decode(errors="replace").strip()
        if not line or "proof-only" in line:
            continue
        if line.startswith(("error:", "error[", "error ")):
            return line[:1000]
        if line.startswith("rattlec:"):
            fallback = line[:1000]
        elif not fallback:
            fallback = line[:1000]
    return fallback or "(no diagnostic)"


def category(message):
    if m := re.match(r"error\[(E\d+)\]", message):
        return m.group(1)
    for key, text in (
        ("unsafe", "unsafe operation or impl"),
        ("float", "floating point requires"),
        ("contract-syntax", "after contract"),
        ("checked-cast", "checked cast"),
        ("includes", "external includes"),
        ("module", "missing or ambiguous module"),
    ):
        if text in message:
            return key
    return "rustc-other" if message.startswith("error") else "other"


def invoke(command, cwd, seconds, *, compile_step=False):
    # Programs can print indefinitely. Stream to files rather than accumulating
    # their full output in the Python process.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        with subprocess.Popen(command, cwd=cwd, stdout=stdout, stderr=stderr,
                              stdin=subprocess.DEVNULL, start_new_session=True) as p:
            try:
                p.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
                return {"timeout": True}
        stdout.seek(0)
        stderr.seek(0)
        excerpt = stderr.read(400)
        result = dict(exit=p.returncode, stdout=hashlib.file_digest(stdout, "sha256").hexdigest(),
                      stderr=excerpt.decode(errors="replace"), has_stderr=bool(excerpt))
        if compile_step and p.returncode:
            result["diagnostic"] = diagnostic(stderr)
            result["category"] = category(result["diagnostic"])
        return result


def measure(root, compiler, src, work, *, compatibility=False, repeat=1):
    row = {}
    executables = {}
    modes = ("official", "preview", "compatibility") if compatibility else ("official", "preview")
    for mode in modes:
        out = work / mode
        out.mkdir()
        if mode == "official":
            cmd, cwd, exe = _plan(root, compiler, src, None, "rattle_preview", True, out, False)
        else:
            exe = out / "program"
            cmd = [sys.executable, "-m", "rattlec", "build", src, "--out-dir",
                   out / "build", "-o", exe]
            if mode == "compatibility":
                cmd.append("--compatibility")
            cwd = Path.cwd()
        build = row[mode] = invoke(cmd, cwd, 60, compile_step=True)
        if build.get("exit") == 0 and exe.is_file():
            run = out / "run"
            run.mkdir()
            build["run"] = invoke([exe], run, 4)
            executables[mode] = exe
    # Preserve the first observation and its exact match score. Repeat only
    # clean disagreements, with independent fresh directories each time.
    for mode in modes[1:]:
        if repeat > 1 and outcome(row, preview=mode) == "difference":
            observations = {}
            for side in ("official", mode):
                if side == "official" and "official_repeat" in row:
                    observations[side] = row["official_repeat"]
                    continue
                observations[side] = [row[side]["run"]]
                for i in range(1, repeat):
                    run_dir = work / side / f"repeat-{i}"
                    run_dir.mkdir()
                    observations[side].append(invoke([executables[side]], run_dir, 4))
                row[side + "_repeat"] = observations[side]
            row[mode + "_overlap"] = clean_overlap(*observations.values())
    return row


def clean_overlap(left, right):
    """Any identical clean outcome among independent repetitions (not a match)."""
    def clean(runs):
        return {(r["exit"], r["stdout"]) for r in runs
                if not r.get("timeout") and r["exit"] >= 0 and not r["has_stderr"]}
    return bool(clean(left) & clean(right))


def outcome(row, *, preview="preview"):
    for key in ("official", preview):
        build = row[key]
        if build.get("timeout"):
            return key + "_compile_timeout"
        if build["exit"] == 1 and "Traceback (" not in build["stderr"]:
            return key + "_rejection"
        if build["exit"] or "run" not in build:
            return key + "_error"
        run = build["run"]
        if run.get("timeout"):
            return key + "_run_timeout"
        if run["exit"] < 0 or run["has_stderr"]:
            return key + "_signal_or_stderr"
    return "match" if row["official"]["run"] == row[preview]["run"] else "difference"


def summary(rows):
    entries = [r for r in rows if r["kind"] == "entry"]
    statuses = Counter(r.get("status", "unmeasured") for r in entries)
    matched = statuses["match"]
    eligible = sum(n for k, n in statuses.items()
                   if not k.startswith("official_") and k != "unmeasured")
    return dict(kinds=dict(Counter(r["kind"] for r in rows)), statuses=dict(statuses),
                matching=matched, eligible=eligible, entries=len(entries),
                match_pct=round(100 * matched / eligible, 2) if eligible else None,
                all_entries_pct=round(100 * matched / len(entries), 2)
                if entries and not statuses["unmeasured"] else None)


def groups(rows):
    buckets = {}
    for row in rows:
        parts = row["path"].split("/")
        bucket = "/".join(parts[:2]) if parts[0] in {"tests", "library"} else parts[0]
        buckets.setdefault(bucket, []).append(row)
    return {name: summary(files) for name, files in sorted(buckets.items())}


def compare_frozen(rows, table, *, status_key="status"):
    with table.open() as source:
        previous = {r["path"]: r["status"] for r in csv.DictReader(source, delimiter="\t")}
    current = {r["path"]: r.get(status_key, "unmeasured") for r in rows if r["kind"] == "entry"}
    frozen = {path for path, status in previous.items() if not status.startswith("official_")}
    before = {path for path in frozen if previous[path] == "match"}
    now = {path for path in frozen if current.get(path) == "match"}
    return dict(eligible=len(frozen), matching=len(now),
                match_pct=round(100 * len(now) / len(frozen), 2) if frozen else None,
                lost=sorted(before - now), gained=sorted(now - before),
                missing=sorted(previous.keys() - current.keys()),
                added=sorted(current.keys() - previous.keys()))


def repeated_observations(rows, mode):
    key = mode + "_overlap"
    repeated = [r for r in rows if key in r]
    return dict(repeated_disagreements=len(repeated),
                observed_overlap=sorted(r["path"] for r in repeated if r[key]),
                no_observed_overlap=sorted(r["path"] for r in repeated if not r[key]))


def threshold_failures(report, guarded=None, compatibility=None):
    failures = []
    for key, threshold in (("frozen", guarded), ("compatibility_frozen", compatibility)):
        if threshold is None:
            continue
        metric = report.get(key, {})
        if metric.get("eligible") != 463:
            failures.append(f"{key}: expected the frozen 463-entry denominator")
        elif metric.get("matching", -1) < threshold:
            failures.append(f"{key}: {metric.get('matching', 0)}/463 matches; required {threshold}")
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Upstream rattle/ workspace")
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--compatibility", action="store_true",
                        help="also measure explicit unchecked native translation (separate score)")
    parser.add_argument("--require-frozen-matches", type=int, metavar="N",
                        help="fail after saving report if guarded exact frozen matches are fewer than N")
    parser.add_argument("--require-compatibility-frozen-matches", type=int, metavar="N",
                        help="same gate for the separate unchecked score (requires --compatibility)")
    parser.add_argument("--repeat", type=int, default=1, metavar="N",
                        help="repeat clean disagreements independently N times (diagnostic only, 1–10)")

    parser.add_argument("--out", type=Path, default=Path("target/inventory.json"))
    args = parser.parse_args()
    if not 1 <= args.repeat <= 10:
        parser.error("--repeat must be between 1 and 10")
    thresholds = (args.require_frozen_matches, args.require_compatibility_frozen_matches)
    if any(n is not None and not 0 <= n <= 463 for n in thresholds):
        parser.error("frozen match thresholds must be in 0–463")
    if args.require_compatibility_frozen_matches is not None and not args.compatibility:
        parser.error("--require-compatibility-frozen-matches requires --compatibility")
    if not args.measure and (args.compatibility or args.repeat != 1 or any(n is not None for n in thresholds)):
        parser.error("measurement options require --measure")
    root = args.root.resolve()
    rows = inventory(root)
    args.out.parent.mkdir(exist_ok=True, parents=True)

    def save():
        stats = summary(rows)
        report = dict(pin=PIN, summary=stats, groups=groups(rows), files=rows)
        if args.measure:
            report["measurement_options"] = dict(compatibility=args.compatibility, repeat=args.repeat)
        if not stats["statuses"].get("unmeasured"):
            baseline = Path(__file__).resolve().parents[1] / "docs/inventory-7304518.tsv"
            report["rejections"] = dict(Counter(
                row["preview"]["category"] for row in rows if row.get("status") == "preview_rejection"
            ).most_common())
            print("rejections", json.dumps(report["rejections"]), flush=True)
            report["frozen"] = compare_frozen(rows, baseline)
            print("frozen", json.dumps(report["frozen"]), flush=True)
            if args.compatibility:
                compat = [dict(r, status=r.get("compatibility_status", "unmeasured")) for r in rows]
                report["compatibility_summary"] = summary(compat)
                report["compatibility_frozen"] = compare_frozen(rows, baseline, status_key="compatibility_status")
                report["compatibility_rejections"] = dict(Counter(
                    row["compatibility"]["category"] for row in rows
                    if row.get("compatibility_status") == "compatibility_rejection"
                ).most_common())
                print("unchecked compatibility frozen", json.dumps(report["compatibility_frozen"]), flush=True)
            if args.repeat > 1:
                report["repeated_observations"] = {
                    mode: repeated_observations(rows, mode)
                    for mode in (("preview", "compatibility") if args.compatibility else ("preview",))
                }
        args.out.write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(stats), flush=True)
        return report
    save()
    if args.measure:
        root, compiler = _toolchain(None, root)
        try:
            for row in rows:
                if row["kind"] != "entry":
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    row.update(measure(root, compiler, root / row["path"], Path(tmp),
                                       compatibility=args.compatibility, repeat=args.repeat))
                row["status"] = outcome(row)
                if args.compatibility:
                    row["compatibility_status"] = outcome(row, preview="compatibility")
                print(row["status"], row["path"], flush=True)
        finally:
            report = save()
        failures = threshold_failures(report, *thresholds)
        if failures:
            raise SystemExit("\n".join(failures))
        if not summary(rows)["eligible"]:
            raise SystemExit("No eligible upstream executions")


if __name__ == "__main__":
    main()
