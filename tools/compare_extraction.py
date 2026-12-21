"""Check both compilation gates on exactly the same source, then compare extracted graphs."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


def main():
    for name, names in (("starvation", "LW"), ("livelock", "AB"), ("bounded", "AB")):
        with TemporaryDirectory() as td:
            root = Path(td)
            args = [sys.executable, "-m", "rattlec.extract", f"examples/{name}.rt", "--names", *names]
            results = []
            for mode in ("preview", "unproved"):
                out = root / f"{mode}.json"
                subprocess.run([*args, "-o", out] + (["--unproved"] if mode == "unproved" else []), check=True)
                results.append(out.read_bytes())
            if results[0] != results[1]:
                raise SystemExit(f"{name}: graph mismatch")
            print(name, "both gates accepted, identical source-derived JSON", sha256(results[0]).hexdigest())


if __name__ == "__main__":
    main()
