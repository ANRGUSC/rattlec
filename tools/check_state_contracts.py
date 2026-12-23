"""End-to-end SRTL safety checks and independent replay on real upstream MIR."""
import json
from pathlib import Path
import subprocess
import sys

from tools.check_demos import CHECK


def main():
    for case, expected in (("split_pair", 1), ("ticket_pair", 0)):
        directory = Path("target/analysis") / case
        graph = directory / "safety.json"
        report = directory / "safety.report.json"
        subprocess.run([sys.executable, "-m", "rattlec.extract", directory / "crate.rtb",
                        "-o", graph, "--invariant", "X ≤ 3", "--ensures", "X ≡ 3"], check=True)
        command = [CHECK, graph, "--always", "contracts_ok"]
        result = subprocess.run(command, text=True, capture_output=True)
        report.write_text(result.stdout)
        data = json.loads(result.stdout)
        print(case, data["verdict"], data.get("contracts"), flush=True)
        if result.returncode != expected or data["verdict"] != ("Violated" if expected else "Verified"):
            raise ValueError(result.stdout)
        if expected:
            if not any(e["offset"] is not None for e in data["prefix"] + data["cycle"]):
                raise ValueError("missing MIR location")
            replay = subprocess.run(command + ["--replay", report], capture_output=True, text=True)
            if replay.returncode != 1 or not json.loads(replay.stdout)["replayed"]:
                raise ValueError("counterexample replay failed")


if __name__ == "__main__":
    main()
