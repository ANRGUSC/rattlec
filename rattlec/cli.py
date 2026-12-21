"""Driver for independent native previews and official builds."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .lower import lower
from .proof import Unavailable, build_unproved, run_proof


def log(*args):
    print("rattlec:", *args, file=sys.stderr, flush=True)


def parser():
    p = argparse.ArgumentParser(prog="rattlec", description=__doc__)
    p.add_argument("--version", action="version", version="rattlec 0.1.0")
    cmds = p.add_subparsers(dest="cmd", required=True)
    for cmd, help_text in (
            ("check", "type and borrow check a module or program"),
            ("build", "link a native preview"),
            ("run", "build and run a preview"),
            ("test", "build and run a Rust test harness"),
            ("emit", "write Rust source and contract metadata without invoking rustc"),
            ("prove", "run the official compiler with proofs only")):
        q = cmds.add_parser(cmd, help=help_text)
        q.add_argument("source", type=Path)
        q.add_argument("--out-dir", type=Path, help="default target/rattlec/<name>")
        if cmd in ("build", "run"):
            q.add_argument("--unproved", action="store_true",
                           help="use upstream build --unproved with no preview guards")
        if cmd != "prove":
            if cmd != "check":
                q.add_argument("-o", "--output", type=Path)
            q.add_argument("--release", action="store_true", help="optimize while retaining guards")
            q.add_argument("--strict", action="store_true", help="reject proof-only obligations")
            q.add_argument("--allow-unsafe", action="store_true", help="unchecked preview of trusted code")
            q.add_argument("--mir", action="store_true", help="also emit rustc textual MIR")
            q.add_argument("--polonius", action="store_true", default=os.getenv("RATTLEC_POLONIUS") == "1",
                           help="use rustup nightly and -Zpolonius=next")
            q.add_argument("--rustc", default=os.getenv("RUSTC"))
            q.add_argument("--prove", action="store_true", help="start official proof in parallel and wait for it")
        q.add_argument("--proof-dir", type=Path)
        q.add_argument("--compiler", help="official Rattle binary")
        q.add_argument("--rattle-root", type=Path)
        q.add_argument("--upstream-target", action="store_true")
        q.add_argument("--proof-timeout", type=float)
    return p


def _report(path, data):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    os.replace(stream.name, path)


def preview(a, rest, report):
    start = time.perf_counter()
    out = a.out_dir
    src = out / "src"
    crate = lower(a.source, allow_unsafe=a.allow_unsafe, strict=a.strict)
    report.update(inputs=crate.hashes, notes=crate.notes, entry=str(crate.entry))
    for n in crate.notes:
        if n["status"] in ("unchecked", "proof-only"):
            log(f"{n['file']}:{n['line']}: {n['status']} {n['kind']}", n.get("reason", ""))
    for rel, text in crate.units.items():
        dest = src / rel
        dest.parent.mkdir(exist_ok=True, parents=True)
        if dest.resolve() in map(Path, crate.hashes):
            raise ValueError("output would overwrite source")
        dest.write_text(text, encoding="utf8")
    entry = src / "main.rs"
    report["rust"] = str(entry)
    if a.cmd == "emit":
        if a.output:
            if len(crate.units) != 1:
                raise ValueError("use --out-dir for multi-file Rust emission")
            if str(a.output.resolve()) in crate.hashes:
                raise ValueError("refusing to overwrite source")
            a.output.parent.mkdir(exist_ok=True, parents=True)
            a.output.write_text(crate.units[Path("main.rs")], encoding="utf8")
        log("emitted", a.output or entry, "(unchecked)")
        report["status"] = "emitted"
        return 0
    compiler = [a.rustc] if a.rustc else (["rustup", "run", "nightly", "rustc"] if a.polonius else ["rustc"])
    flags = ["--edition=2021", "--crate-name", "rattle_preview",
             "-C", "overflow-checks=yes", "-C", "debug-assertions=yes"]
    if a.cmd == "test":
        flags.append("--test")
    else:
        flags += ["-C", "panic=abort"]
    if a.allow_unsafe:
        flags += ["--cfg", "rattlec_allow_unsafe"]
        log("WARNING: unchecked unsafe code permitted")
    else:
        flags += ["-F", "unsafe-code"]
    if a.polonius:
        flags += ["-Zpolonius=next"]
    if a.release:
        flags += ["-O"]
    if a.cmd == "check":
        flags += ["--crate-type=lib"]
    binary = (getattr(a, "output", None) or out / ("tests" if a.cmd == "test" else "preview")).resolve()
    if str(binary) in crate.hashes or binary.is_relative_to(src) or binary in {
            out / "preview.json", out / "preview.mir"}:
        raise ValueError("refusing to overwrite source")
    if a.mir:
        report["mir"] = str(out / "preview.mir")
    kind = "metadata" if a.cmd == "check" else "link"
    dest = out / "check.rmeta" if a.cmd == "check" else binary
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        emit = f"{kind}={tmp}/artifact"
        if a.mir:
            emit += f",mir={tmp}/preview.mir"
        # Explicit --emit paths only isolate the final artifacts. rustc
        # otherwise deposits same-named .rcgu.o files in the shared cwd.
        cmd = compiler + [str(entry), "--out-dir", tmp, "--emit=" + emit] + flags
        report.update(command=cmd, borrow_checker="polonius-next" if a.polonius else "rustc-default")
        try:
            build = subprocess.run(cmd)
        except FileNotFoundError:
            log(f"missing {compiler[0]}. Install Rust or specify --rustc")
            report["status"] = "unavailable"
            return 2
        if build.returncode:
            report["status"] = "rejected" if build.returncode == 1 else "compiler-error"
            return 1 if build.returncode == 1 else 2
        os.replace(Path(tmp) / "artifact", dest)
        if a.mir:
            os.replace(Path(tmp) / "preview.mir", out / "preview.mir")
    report.update(status="checked" if kind == "metadata" else "built",
                  build_s=round(time.perf_counter()-start, 6), artifact=str(dest))
    _report(out / "preview.json", report)
    log(report["status"], dest, f"({report['build_s']:.3f}s, preview only)")
    if a.cmd in ("run", "test"):
        code = subprocess.run([str(binary), *rest]).returncode
        report["exit_code"] = code
        return code if code >= 0 else 128 - code
    return 0


def official_preview(a, rest, report):
    log("WARNING: upstream --unproved. No runtime contracts or memory safety guarantee")
    dest = (a.output or a.out_dir / "unproved").resolve()
    start = time.perf_counter()
    try:
        status, inputs, cmd = build_unproved(a.source, dest, compiler=a.compiler, rattle_root=a.rattle_root)
    except Unavailable as err:
        log(err)
        report.update(status="unavailable", message=str(err))
        return 2
    report.update(command=cmd, inputs=inputs, build_s=round(time.perf_counter()-start, 6))
    if status:
        report["status"] = "rejected" if status == 1 else "compiler-error"
        return 1 if status == 1 else 2
    report.update(status="built", artifact=str(dest))
    _report(a.out_dir / "unproved.json", report)
    log("built", dest, f"({report['build_s']:.3f}s, upstream unproved)")
    if a.cmd == "run":
        code = subprocess.run([str(dest), *rest]).returncode
        report["exit_code"] = code
        return code if code >= 0 else 128 - code
    return 0


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    sep = args.index("--") if "--" in args else len(args)
    p = parser()
    a = p.parse_args(args[:sep])
    rest = args[sep+1:]
    if rest and a.cmd not in ("run", "test"):
        p.error("program arguments require run or test")
    if a.proof_timeout is not None and a.proof_timeout <= 0:
        p.error("proof timeout must be positive")
    name = a.source.resolve().stem or "preview"
    a.out_dir = (a.out_dir or Path("target/rattlec") / name).resolve()
    proof_dir = (a.proof_dir or a.out_dir / "proof").resolve()
    if getattr(a, "output", None) and a.output.resolve().is_relative_to(proof_dir):
        p.error("preview output must be outside the proof directory")
    if a.out_dir.is_relative_to(proof_dir) or proof_dir.is_relative_to(a.out_dir / "src"):
        p.error("use separate directories for preview and proof outputs")
    unproved = getattr(a, "unproved", False)
    if unproved and (a.strict or a.allow_unsafe or a.mir or a.release or a.polonius):
        p.error("upstream --unproved cannot apply preview checks, --release, --mir or --polonius")
    if getattr(a, "output", None) and a.output.resolve() in {
            a.out_dir / "unproved.json", a.out_dir / "preview.json"}:
        p.error("executable output must be separate from the build report")
    mode = "unproved" if unproved else "preview"
    report = {"mode": mode, "verified": False, "status": "running"}
    rc = 0
    try:
        a.out_dir.mkdir(parents=True, exist_ok=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            proof = None
            if a.cmd == "prove" or a.prove:
                log("starting official proof in", proof_dir)
                proof = pool.submit(run_proof, a.source, proof_dir, compiler=a.compiler,
                                    timeout=a.proof_timeout, rattle_root=a.rattle_root,
                                    upstream_target=a.upstream_target)
            if a.cmd != "prove":
                path = a.out_dir / (mode + ".json")
                _report(path, report)
                try:
                    rc = (official_preview if unproved else preview)(a, rest, report)
                except (ValueError, RecursionError) as exc:
                    log(exc)
                    report.update(status="rejected", message=str(exc))
                    rc = 1
                except OSError as exc:
                    log(exc)
                    report.update(status="error", message=str(exc))
                    rc = 2
                _report(path, report)
            if proof:
                result = proof.result()
                log("official proof", result["status"], result["message"])
                if result["status"] != "proved":
                    return 3
                inputs = report.get("inputs", {})
                if any(result.get("source_hashes", {}).get(f) != h or
                       hashlib.sha256(Path(f).read_bytes()).hexdigest() != h
                       for f, h in inputs.items()):
                    log("source changed during build. Discard the combined result and rebuild")
                    return 3
        return rc
    except OSError as exc:
        log(exc)
        return 2

