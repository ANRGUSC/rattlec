"""Generate real executable MIR fixtures from the pinned upstream compiler."""
import subprocess
from pathlib import Path

from rattlec.mir import stages
from rattlec.proof import _toolchain


def main():
    root, binary = _toolchain(None, None)
    out = Path("target/analysis").resolve()
    examples = Path("examples").resolve()
    for source in [examples / "increment.rt", *sorted((examples / "interleavings").glob("*.rt"))]:
        work = out / source.stem
        work.mkdir(parents=True, exist_ok=True)
        result = subprocess.run(stages(root, binary, source, work)[0], cwd=root, timeout=90)
        print(source.name, result.returncode, flush=True)
        if source.name == "increment.rt":
            result.check_returncode()


if __name__ == "__main__":
    main()
