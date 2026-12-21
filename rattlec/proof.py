"""Drive the pinned *official* Rattle toolchain on the original crate.

'build' is exclusively an unproved command. Only the upstream Bazel rule
requests contracts, theorems and the final verdict. Never fall back between them.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

PIN = "3237c1496bb7566637d2bacf51c67d8c984d4e56"
LIBS = ("core", "os", "access", "heap", "global", "alloc", "std")


class Unavailable(Exception):
    """The oracle cannot be called with this configuration."""


def _toolchain(compiler, root):
    compiler = compiler or os.getenv("RATTLE_BIN")
    root = root or os.getenv("RATTLE_ROOT")
    if not (compiler or root):
        raise Unavailable("Set RATTLE_ROOT to the pinned Rattle directory containing build/rattle")
    if compiler:
        compiler = Path(compiler).expanduser().absolute()
    root = Path(root).expanduser().resolve() if root else compiler.parent.parent.resolve()
    if (root / "rattle/MODULE.bazel").is_file():
        root /= "rattle"
    binary = root / "build/rattle"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise Unavailable(f"Missing executable {binary}. Bootstrap the pinned compiler first")
    if compiler and (not compiler.is_file() or not compiler.samefile(binary)):
        raise Unavailable(f"Bazel uses {binary}, which differs from the selected compiler")
    git = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                         capture_output=True, text=True, timeout=10)
    if git.returncode or git.stdout.strip() != PIN:
        raise Unavailable(f"Expected anthropics/rattle checkout at {PIN} under {root}")
    return root, binary


def _entry(source):
    src = Path(source).resolve()
    if src.is_dir():
        for base in (src / "src", src):
            candidates = [base / f"main.{ext}" for ext in ("rt", "rs") if (base / f"main.{ext}").is_file()]
            if len(candidates) > 1:
                raise ValueError(f"Ambiguous crate entry point in {base}")
            if candidates:
                src = candidates[0]
                break
    if not src.is_file() or src.suffix not in (".rt", ".rs"):
        raise ValueError(f"Expected a .rt/.rs binary crate root, got {src}")
    crate = src.parent.parent if src.parent.name == "src" else None
    name = crate.name if crate else src.stem
    name = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    if not name or name[0].isdigit() or name in LIBS:
        name = "app_" + name
    return src, crate, name


def _write(path, contents):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False) as tmp:
        tmp.write(contents)
    os.replace(tmp.name, path)


def _stage(src, crate, dest):
    """Snapshot one crate, never importing BUILD scripts from the input."""
    if crate:
        for folder in ("src", "specs", "lemmas", "proofs"):
            tree = crate / folder
            if not tree.exists():
                continue
            if tree.is_symlink() or any(p.is_symlink() for p in tree.rglob("*")):
                raise ValueError(f"Cannot snapshot symlinks under {tree}")
            shutil.copytree(tree, dest / folder)
    else:
        (dest / "src").mkdir()
        shutil.copyfile(src, dest / "src" / src.name)
    # Upstream requires the user to opt into the default tactic even for
    # reflexive arithmetic. Supply it only in an otherwise proof-free snapshot.
    proofs = dest / "proofs"
    if not proofs.exists():
        proofs.mkdir()
        (proofs / "Lib.antt").write_text(
            "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n")
    return "src/" + src.name


def _module(root):
    # One Bazel server and library cache per toolchain, even across test cases.
    home = Path(os.getenv("XDG_CACHE_HOME", Path.home() / ".cache"))
    key = hashlib.sha256(os.fsencode(root)).hexdigest()[:20]
    ws = home.resolve() / "rattlec" / PIN / key
    ws.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(ws / "MODULE.bazel", 'bazel_dep(name = "rattle")\n'
           f'local_path_override(module_name = "rattle", path = {json.dumps(str(root))})\n')
    _write(ws / ".bazelversion", (root / ".bazelversion").read_text())
    return ws


def _upstream(root, src, crate, name, bazel):
    """Allow the pinned examples' own dependency lists, never arbitrary build targets."""
    if (not crate or crate.parent not in (root / "tests/programs", root / "tests/first_programs")
            or name != crate.name or src.stem != "main"):
        raise ValueError("Expected an upstream program_test under tests/programs or tests/first_programs")
    package = crate.relative_to(root)
    try:
        tree = ast.parse((crate / "BUILD.bazel").read_text())
    except SyntaxError as exc:
        raise ValueError("Cannot identify a proved program_test in BUILD.bazel") from exc
    calls = [stmt.value for stmt in tree.body if isinstance(stmt, ast.Expr)
             and isinstance(stmt.value, ast.Call) and isinstance(stmt.value.func, ast.Name)
             and stmt.value.func.id == "program_test"]
    for call in calls:
        args = {k.arg: k.value for k in call.keywords}
        if not isinstance(args.get("name"), ast.Constant) or args["name"].value != name:
            continue
        if call.args or {None, "proved", "unproved", "root", "axioms", "rust_deps", "cc_deps"} & args.keys():
            break
        cmd = [bazel, "--ignore_all_rc_files", "build", "--define=checked=off",
               "--@rules_rust//rust/toolchain/channel=nightly", f"//{package}:{name}"]
        return cmd, root, root / "bazel-bin" / package / name
    raise ValueError(f"Unsupported upstream proof target in {package}")


def _plan(root, compiler, src, crate, name, unproved, temp, upstream_target):
    if unproved:
        interfaces = [root / f"bazel-bin/library/{lib}/{lib}.rti" for lib in LIBS]
        for file in interfaces:
            if not file.is_file():
                raise Unavailable(f"Missing {file}. Build the upstream library code first")
        if "," in str(src) or any("," in str(file) for file in interfaces):
            raise ValueError("Rattle's --unproved paths cannot contain commas")
        binary = temp / "program"
        cmd = [str(compiler), "build", "--unproved", "--crate-name", name,
               "--output", str(binary), "--library-crates", ",".join(LIBS),
               *(f"{lib}={file}" for lib, file in zip(LIBS, interfaces)),
               f"{name}={src},core,std"]
        return cmd, root, binary
    bazel = shutil.which("bazel")
    if not bazel:
        raise Unavailable("Install Bazelisk as bazel to run the official proofs")
    if upstream_target:
        return _upstream(root, src, crate, name, str(Path(bazel).absolute()))
    entry = _stage(src, crate, temp)
    _write(temp / "BUILD.bazel",
           'load("@rattle//bazel:rules.bzl", "rattle_binary")\n'
           f'rattle_binary(name = "{name}", root = {json.dumps(entry)}, '
           'deps = ["@rattle//library/std"], proved = True)\n')
    cmd = [str(Path(bazel).absolute()), "--ignore_all_rc_files", "build",
           "--define=checked=off", "--disk_cache=" + str(temp.parent / ".disk-cache"),
           f"//{temp.name}:{name}"]
    return cmd, temp.parent, temp.parent / "bazel-bin" / temp.name / name


def _failure(log):
    with log.open("rb") as f:
        f.seek(max(0, log.stat().st_size - 131072))
        text = f.read().decode(errors="replace")
    if re.search(r"compiler bug|out of memory|no such package|failed to fetch|no space left", text, re.I):
        return "infrastructure"
    if re.search(r"\.(?:rt|rs|antt):\d+", text):
        return "diagnostic"
    return "unknown"


def _digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _source_hashes(src, crate, staged):
    """Index the compiler inputs by their original absolute filenames."""
    if not crate:
        return {str(src): _digest(staged / "src" / src.name if staged else src)}
    tree = (staged or crate) / "src"
    return {
        str(crate / "src" / f.relative_to(tree)): _digest(f)
        for f in sorted(tree.rglob("*")) if f.suffix in (".rt", ".rs") and f.is_file()
    }


def run_proof(source, out_dir, *, compiler=None, timeout=None, unproved=False,
              rattle_root=None, upstream_target=False) -> dict:
    """Build the original program, never run it. Use a dedicated output directory."""
    start = time.monotonic()
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    log = out / "build.log"
    status = out / "status.json"
    dest = out / ("unproved" if unproved else "proved")
    result = dict(status="running", mode="unproved" if unproved else "proof",
                  pin=PIN, source=str(Path(source).resolve()), log=str(log),
                  message="", failure_kind=None, binary=None, returncode=None,
                  command=None, elapsed_s=0.0)
    _write(status, json.dumps(result, indent=2) + "\n")
    dest.unlink(missing_ok=True)
    with log.open("wb") as stream:
        try:
            if unproved and upstream_target:
                raise ValueError("An upstream proof target cannot be requested with unproved=True")
            src, crate, name = _entry(source)
            root, binary = _toolchain(compiler, rattle_root)
            result["compiler_sha256"] = _digest(binary)
            staged = not (unproved or upstream_target)
            parent = _module(root) if staged else out
            with tempfile.TemporaryDirectory(prefix="case_", dir=parent) as tmp:
                cmd, cwd, artifact = _plan(root, binary, src, crate, name, unproved, Path(tmp), upstream_target)
                result["automatic_tactic"] = bool(staged and not (crate and (crate / "proofs").exists()))
                inputs = _source_hashes(src, crate, Path(tmp) if staged else None)
                if str(src) not in inputs:
                    raise ValueError("Source disappeared while preparing the proof")
                result.update(source_sha256=inputs[str(src)], source_hashes=inputs)
                result.update(command=cmd, cwd=str(cwd))
                _write(status, json.dumps(result, indent=2) + "\n")
                run = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stream,
                                     stderr=subprocess.STDOUT, timeout=timeout)
                result["returncode"] = run.returncode
                if run.returncode:
                    result.update(status="failed", failure_kind=_failure(log),
                                  message=f"Official build exited {run.returncode}. See {log}")
                elif not artifact.is_file() or not artifact.stat().st_size or not os.access(artifact, os.X_OK):
                    raise ValueError("Official build exited successfully without an executable")
                else:
                    # In the pinned rules _publish copies NAME.verdict verbatim.
                    # Successful Bazel output alone could also be an unproved build.
                    candidate = Path(tmp) / "published"
                    shutil.copy2(artifact, candidate)
                    digest = _digest(candidate)
                    if not unproved:
                        verdict = artifact.with_name(name + ".verdict")
                        if not verdict.is_file() or _digest(verdict) != digest:
                            raise ValueError("Missing or mismatched official verdict executable")
                        result["verdict_sha256"] = digest
                    shutil.copy2(candidate, dest)
                    result["binary_sha256"] = digest
                    result.update(status="unproved" if unproved else "proved", binary=str(dest),
                                  message="Built without proofs" if unproved else "Official Rattle verdict passed")
        except subprocess.TimeoutExpired as exc:
            result.update(status="timeout", message=f"Timed out after {exc.timeout} seconds")
        except (Unavailable, FileNotFoundError) as exc:
            result.update(status="unavailable", message=str(exc), failure_kind="infrastructure")
        except (OSError, ValueError) as exc:
            result.update(status="error", message=str(exc), failure_kind="infrastructure")
        if result["binary"] is None:
            stream.write((result["message"] + "\n").encode())
    result["elapsed_s"] = round(time.monotonic() - start, 3)
    _write(status, json.dumps(result, indent=2) + "\n")
    return result


def build_unproved(source, output, *, compiler=None, rattle_root=None):
    """Low-overhead official CLI path. No proof or executable contract checks."""
    src, crate, name = _entry(source)
    root, binary = _toolchain(compiler, rattle_root)
    dest = Path(output).resolve()
    if dest in (src, binary.resolve()):
        raise ValueError("Refusing to overwrite a compiler input")
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        cmd, cwd, artifact = _plan(root, binary, src, crate, name, True, Path(tmp), False)
        inputs = _source_hashes(src, crate, None)
        if str(dest) in inputs:
            raise ValueError("Refusing to overwrite a source file")
        status = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL).returncode
        if status == 0:
            if not artifact.is_file() or not os.access(artifact, os.X_OK):
                raise OSError("Official compiler produced no executable")
            os.replace(artifact, dest)
        return status, inputs, cmd
