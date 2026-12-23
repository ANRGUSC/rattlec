"""Generate and analyze real Rattle executable MIR with the pinned compiler."""
from pathlib import Path

from rattlec.analyze import build
from rattlec.proof import _toolchain
from tools.mir_matrix import run
from tools.check_graphs import PAIRS, source


def main():
    root, binary = _toolchain(None, None)
    out = Path("target/analysis").resolve()
    samples = [Path("examples") / (name + ".rt") for name in
               ("increment", "atomic_steps", "starvation", "livelock")]
    samples.extend(map(source, PAIRS))
    for path in samples:
        result = build(path, out / path.stem, root, binary)
        if path.stem == "increment":
            if len(result["source_sites"]) != 2 or any(
                    len(site["candidate_functions"]) != 1 for site in result["source_sites"]):
                raise ValueError("missing increment contract metadata or function")
        print(path.name, result["artifact_sha256"], flush=True)
    run(out, root, binary)


if __name__ == "__main__":
    main()
