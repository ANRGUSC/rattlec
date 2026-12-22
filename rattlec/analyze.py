"""Compile a trusted single-file crate and retain both source contracts and executable MIR."""
import argparse
import json
from pathlib import Path
import subprocess

from .contract_map import contract_map
from .mir import stages
from .mir_analysis import analyze
from .proof import _toolchain


def summarize(source, work):
    artifact = work / "crate.rtb"
    metadata = contract_map(source, artifact)
    report = analyze(artifact, compiler="178810e5606b0129")
    if metadata["artifact_sha256"] != report["artifact_sha256"]:
        raise ValueError("artifact changed during analysis")
    # Name candidates are navigation aids only. A match does not prove binding.
    import copy
    report["source_sites"] = copy.deepcopy(metadata["sites"])
    for site in report["source_sites"]:
        site["candidate_functions"] = [
            fn["id"] for fn in report["functions"]
            if fn["name"] == "rattle_preview::" + site["name"] and fn["has_body"]
        ]
    for name, content in (("contracts", metadata), ("cfg", report)):
        (work / (name + ".json")).write_text(json.dumps(content, indent=2) + "\n")
    return report


def build(source, work, root, binary):
    work.mkdir(parents=True, exist_ok=False)
    # Compile exactly the same bytes the contract scanner sees.
    snapshot = work / ("source" + source.suffix)
    snapshot.write_bytes(source.read_bytes())
    command = stages(root, binary, snapshot, work)[0]
    subprocess.run(command, cwd=root, timeout=90, check=True)
    return summarize(snapshot, work)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    root, binary = _toolchain(None, None)
    work = args.out_dir.resolve()
    try:
        build(args.source, work, root, binary)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(work / "crate.rtb")


if __name__ == "__main__":
    main()
