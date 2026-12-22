"""Feasibility probe for the pinned upstream MIR phase, not preview compatibility."""
import hashlib
import json
import subprocess
import time
from pathlib import Path

from rattlec.proof import _toolchain, PIN

CASES = {
    "increment": Path(__file__).resolve().parents[1] / "examples/increment.rt",
    "named_impls": Path("tests/language/named_impls/src/main.rt"),
    "pinned_objects": Path("tests/language/futures/pinned_objects/src/main.rt"),
    "detached_destructors": Path("tests/programs/destructors/detached/src/main.rt"),
}


def main():
    root, binary = _toolchain(None, None)
    out = Path("target/mir-probe").resolve()
    out.mkdir(parents=True, exist_ok=True)
    args = []
    for name in ("core", "std"):
        interface = root / f"bazel-bin/library/{name}/{name}.rti"
        codegen = interface.with_suffix(".rtc")
        if not interface.is_file():
            raise SystemExit(f"Missing library interface: {interface}")
        args += ["--interface", str(interface)]
        if codegen.is_file():
            args += ["--codegen-interface", str(codegen)]
    rows = []
    for name, source in CASES.items():
        source = root / source if not source.is_absolute() else source
        mir = out / (name + ".rtm")
        if mir.exists():
            mir.unlink()
        command = [str(binary), "mir", "--crate-name", "rattle_probe",
                   "--output", str(mir), *args, str(source)]
        started = time.monotonic()
        row = {"case": name, "source": source.name,
               "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
        try:
            proc = subprocess.run(command, cwd=root, capture_output=True, timeout=120)
            row["exit"] = proc.returncode
            row["stderr"] = proc.stderr.decode(errors="replace")[-4000:]
        except subprocess.TimeoutExpired:
            row["timeout"] = True
        row["seconds"] = round(time.monotonic() - started, 3)
        if row.get("exit") == 0 and mir.is_file() and mir.stat().st_size:
            data = mir.read_bytes()
            row.update(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), emitted=True)
        rows.append(row)
        print(json.dumps(row), flush=True)
    (out / "summary.json").write_text(json.dumps({"pin": PIN, "cases": rows}, indent=2) + "\n")
    if not all(r.get("emitted", False) for r in rows):
        raise SystemExit("One or more MIR emissions did not succeed")


if __name__ == "__main__":
    main()
