"""Exercise extraction, liveness, fairness and replay against the real Rust checker."""
from pathlib import Path
import argparse
import json
import subprocess
import sys

CHECK = "model-checker/target/debug/rattlec-check"
OUT = Path("target/demos")
SAMPLES = None


def verify(name, labels, query, expected, *, fair="strong", extra=(), limit=10000):
    stem = name + "-" + fair + ("-acquisition" if extra else "") + f"-{limit}"
    path = OUT / f"{stem}.json"
    source = SAMPLES / name / "crate.rtb" if SAMPLES else Path(f"examples/{name}.rt")
    result = subprocess.run([sys.executable, "-m", "rattlec.extract", source,
                             "-o", path, "--names", *labels, "--limit", str(limit)])
    if result.returncode != (2 if expected == "Inconclusive" else 0):
        raise SystemExit(f"{stem}: unexpected extraction status {result.returncode}")
    args = [CHECK, path, *query, "--fair", fair, *extra]
    p = subprocess.run(args, capture_output=True, text=True)
    data = json.loads(p.stdout)
    report = OUT / f"{stem}.report.json"
    report.write_text(json.dumps(data, indent=2) + "\n")
    print(stem, data["verdict"], data.get("reason", ""), flush=True)
    if data["verdict"] != expected or p.returncode != ["Verified", "Violated", "Inconclusive"].index(expected):
        raise SystemExit(p.stdout + p.stderr)
    if expected == "Violated":
        if not data["cycle"] or not data["replayed"]:
            raise SystemExit("missing replay")
        print("cycle", [step["action"] for step in data["cycle"]])
        replay = subprocess.run(args + ["--replay", report], capture_output=True, text=True)
        if replay.returncode != 1 or not json.loads(replay.stdout)["replayed"]:
            raise SystemExit(f"failed replay: {replay.stdout}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mir-samples", type=Path)
    SAMPLES = parser.parse_args().mir_samples
    if SAMPLES:
        OUT = SAMPLES / "reports"
    OUT.mkdir(exist_ok=True, parents=True)
    lock = ["--response", "req_W", "grant_W"]
    retry = ["--eventually", "done_A"]
    for fairness in ("weak", "strong"):
        verify("starvation", "LW", lock, "Violated", fair=fairness)
    verify("starvation", "LW", lock, "Verified", extra=["--strong-action", "acquire_W"])
    verify("livelock", "AB", retry, "Violated")
    if not SAMPLES:
        verify("bounded", "AB", retry, "Verified")
    verify("livelock", "AB", retry, "Inconclusive", limit=2)
