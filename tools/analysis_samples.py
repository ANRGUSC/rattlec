"""Generate real executable MIR fixtures from the pinned upstream compiler."""
import json
import subprocess

from rattlec.contract_map import contract_map
from pathlib import Path

from rattlec.mir import stages
from rattlec.proof import _toolchain


def main():
    root, binary = _toolchain(None, None)
    out = Path("target/analysis").resolve()
    examples = Path("examples").resolve()
    for source in [examples / "increment.rt", examples / "atomic_steps.rt",
                   examples / "starvation.rt", examples / "livelock.rt",
                   *sorted((examples / "interleavings").glob("*.rt"))]:
        work = out / source.stem
        work.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(stages(root, binary, source, work)[0], cwd=root, timeout=90)
        print(source.name, result.returncode, flush=True)
        if result.returncode == 0:
            metadata = contract_map(source, work / "crate.rtb")
            (work / "contracts.json").write_text(json.dumps(metadata, indent=2) + "\n")
        if source.name in {"increment.rt", "atomic_steps.rt"}:
            result.check_returncode()


if __name__ == "__main__":
    main()
