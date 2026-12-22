"""Staged upstream MIR backend for trusted sources. No verdict or preview guards."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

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
    report = dict(pin=PIN, verified=False, guards=False, backend="upstream-mir", stages=[])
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True, help="new artifact directory")
    parser.add_argument("--rattle-root", type=Path)
    args = parser.parse_args(argv)
    try:
        root, binary = _toolchain(None, args.rattle_root)
        print(compile_mir(root, binary, args.source.resolve(strict=True), args.out_dir.resolve()))
    except (Unavailable, ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
