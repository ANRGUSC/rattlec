"""Staged upstream MIR backend for trusted sources. No verdict or preview guards."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
import sys

from .proof import LIBS, PIN, _toolchain, Unavailable


def stages(root, binary, source, directory):
    def libraries(names, suffix):
        return [root / "bazel-bin" / "library" / n / (n + suffix) for n in names]

    def command(step, output, *inputs):
        return [binary, step, "--crate-name", "rattle_preview", "--output", directory / output, *inputs]

    deps = []
    for ext, flag in ((".rti", "--interface"), (".rtc", "--codegen-interface")):
        for path in libraries(("core", "std"), ext):
            deps.extend([flag, path])
    return [
        command("bodies", "crate.rtb", *deps, source),
        command("object", "crate.rts", directory / "crate.rtb", *libraries(LIBS, ".rtg")),
        command("link", "program", "--unproved", *libraries(LIBS, ".rts"), directory / "crate.rts"),
    ]


def compile_mir(root, binary, source, directory):
    directory.mkdir(parents=True, exist_ok=False)
    report = dict(source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(), pin=PIN, verified=False, guards=False, backend="upstream-mir", stages=[])
    try:
        for cmd in stages(root, binary, source, directory):
            output = Path(cmd[5])
            start = time.monotonic()
            result = subprocess.run(cmd, cwd=root, timeout=90)
            entry = dict(step=cmd[1], exit=result.returncode, seconds=round(time.monotonic()-start, 4))
            report["stages"].append(entry)
            if result.returncode or not output.is_file() or not output.stat().st_size:
                raise ValueError(f"{cmd[1]} failed to produce {output.name}")
            entry.update(bytes=output.stat().st_size, sha256=hashlib.sha256(output.read_bytes()).hexdigest())
        program = directory / "program"
        program.chmod(0o700)
        return program
    finally:
        (directory / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def _invoke(cmd, cwd, seconds, *, compile_step):
    result = subprocess.run(cmd, cwd=cwd, timeout=seconds)
    return {"exit": result.returncode}


def hybrid(root, binary, source, work, invoke=_invoke):
    """Choose the backend before execution. Never retry a running program."""
    work.mkdir(parents=True, exist_ok=False)
    exe = work / "native"
    report = dict(backend="native", verified=False, pin=PIN)
    try:
        native = invoke([sys.executable, "-m", "rattlec", "build", source, "--compatibility",
                         "--out-dir", work / "output", "-o", exe], Path.cwd(), 60, compile_step=True)
        report["native"] = native
        metadata = work / "output" / "compatibility.json"
        status = json.loads(metadata.read_text()).get("status") if metadata.exists() else None
        if native.get("exit") == 1 and status == "rejected":
            report["backend"] = "mir"
            try:
                exe = compile_mir(root, binary, source, work / "mir")
                build = dict(exit=0, stderr="")
            except ValueError as exc:
                build = dict(exit=1, stderr=str(exc))
            report["mir"] = json.loads((work / "mir/report.json").read_text())
        else:
            build = dict(native)
            if native.get("exit") == 0 and (status != "built" or not exe.is_file()):
                build = dict(exit=2, stderr="Missing native artifact or build metadata")
        report["preview"] = build
        if build.get("exit") == 0:
            report["artifact"] = str(exe.relative_to(work))
        return exe, report
    finally:
        (work / "hybrid.json").write_text(json.dumps(report, indent=2) + "\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True, help="new artifact directory")
    parser.add_argument("--rattle-root", type=Path)
    parser.add_argument("--hybrid", action="store_true", help="try unchecked native compatibility first")
    args = parser.parse_args(argv)
    print("Trusted sources only. No proof verdict. MIR builds have no preview guards.", file=sys.stderr)
    try:
        root, binary = _toolchain(None, args.rattle_root)
        source, work = args.source.resolve(strict=True), args.out_dir.resolve()
        if args.hybrid:
            exe, report = hybrid(root, binary, source, work)
            if report["preview"]["exit"]:
                parser.error("Build failed. See hybrid.json")
            print(exe)
        else:
            print(compile_mir(root, binary, source, work))
    except (Unavailable, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
