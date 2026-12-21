"""Serve an explicit Rattle transition system through the stateright-frontends client."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile
import time


@dataclass(frozen=True)
class Snapshot:
    values: tuple[int, ...]
    labels: frozenset[str]


class ModelError(RuntimeError):
    """A callback failed, so treating this state as terminal would be unsound."""


def _stage(source: Path, work: Path) -> Path:
    if source.suffix not in (".rt", ".rs"):
        raise ValueError("expected a single .rt or .rs module")
    shutil.copyfile(source, work / ("model" + source.suffix))
    entry = work / "main.rs"
    shutil.copyfile(Path(__file__).with_name("driver.rs"), entry)
    return entry


def _parse(data: bytes, initial: bool):
    if not data.endswith(b"\n") or data.count(b"\n") != 1:
        raise ModelError("invalid row framing")
    header, *cells = data[:-1].decode("utf8").split("\t")
    if header != "row":
        raise ModelError("unexpected output on model stdout")
    row = []
    for cell in cells:
        try:
            action, numbers, names = cell.split("|")
            values = tuple(map(int, numbers.split(","))) if numbers else ()
            labels = frozenset(names.split(",")) if names else frozenset()
        except ValueError as exc:
            raise ModelError("invalid transition encoding") from exc
        if bool(action) == initial or "" in labels:
            raise ModelError("invalid action or state label")
        row.append((action, Snapshot(values, labels)))
    return row


def _request(proc, timeout, state=None):
    request = "initial" if state is None else "next " + " ".join(map(str, state.values))
    # Keep a request within the atomic pipe-write limit on Linux.
    if len(request) >= 4096:
        raise ModelError("state exceeds 4095-byte request limit")
    try:
        proc.stdin.write((request + "\n").encode("ascii"))
        proc.stdin.flush()
    except BrokenPipeError as exc:
        raise ModelError("model worker exited") from exc
    deadline = time.monotonic() + timeout
    buf = bytearray()
    while not buf.endswith(b"\n"):
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([proc.stdout], [], [], remaining)[0]:
            raise ModelError(f"model callback timed out at {request}")
        chunk = os.read(proc.stdout.fileno(), 65536)
        if not chunk:
            raise ModelError(f"model worker failed at {request}, see stderr")
        buf.extend(chunk)
        if len(buf) > 8 * 1024 * 1024:
            raise ModelError("model row exceeds 8 MiB")
    return _parse(bytes(buf), state is None)


@contextmanager
def Model(source, *, params=(), callback_timeout=5.0, strict=False, unproved=False):
    """Compile once and yield an upstream sr.Model. Use check and replay inside the context."""
    import stateright as sr

    if strict and unproved:
        raise ValueError("strict checks require the guarded compiler")
    params = tuple(params)
    if callback_timeout <= 0:
        raise ValueError("callback_timeout must be positive")
    if any(type(n) is not int or not -(2**63) <= n < 2**63 for n in params):
        raise ValueError("parameters must be signed 64-bit integers")
    with tempfile.TemporaryDirectory(prefix="rattlec-model-") as folder:
        work = Path(folder)
        entry = _stage(Path(source), work)
        binary = work / "worker"
        cmd = [sys.executable, "-m", "rattlec", "build", str(entry),
               "--out-dir", str(work / "build"), "-o", str(binary)]
        if unproved:
            cmd.append("--unproved")
        if strict:
            cmd.append("--strict")
        subprocess.run(cmd, check=True)
        with subprocess.Popen([str(binary), *map(str, params)], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, cwd=work) as proc:
            try:
                initial = [s for _, s in _request(proc, callback_timeout)]
                yield sr.Model(initial, lambda s: _request(proc, callback_timeout, s))
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
