"""Compare native workers on the same channel, queries, replay and invalid contract."""
from contextlib import contextmanager
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from bridge import Model, ModelError
from bridge.channel import SOURCE, properties


def run(source, unproved, n):
    start = perf_counter()
    with Model(source, params=[n], unproved=unproved) as m:
        ready = perf_counter()
        result = m.check(*properties(), mode="Terminal", backend="stateright-tl", timeout=30)
        checked = perf_counter()
        traces = 0
        for prop in result.results:
            if prop.trace is not None:
                m.replay(prop.trace, result.mode)
                traces += 1
        finish = perf_counter()
        limited = m.check(*properties(), limits={"states": 2*n}, timeout=30)
        assert all(r.verdict == "Inconclusive" for r in limited.results)
        return dict(ready_ms=round((ready-start)*1000, 2), check_ms=round((checked-ready)*1000, 2),
                    replay_ms=round((finish-checked)*1000, 2), states=result.complete.states,
                    edges=result.complete.edges, traces=traces,
                    verdicts={r.name:r.verdict for r in result.results})


def main():
    rows = []
    for n in [4, 4, 4, 4, 4, 4, 32, 32, 32]:
        row = {}
        for backend in (["unproved", "preview"] if len(rows)%2 == 0 else ["preview", "unproved"]):
            row[backend] = run(SOURCE, backend=="unproved", n)
            print(n, backend, json.dumps(row[backend]), flush=True)
        for k in ("states", "edges", "verdicts", "traces"):
            assert row["unproved"][k] == row["preview"][k], k
        rows.append(row)
    for batch in (rows[1:6],rows[6:]):
        for b in ("unproved","preview"):
            print(b, batch[0][b]["states"], "states, median ms",
                  {k:median(row[b][k] for row in batch) for k in ("ready_ms","check_ms","replay_ms")})
    with TemporaryDirectory() as temp:
        path = Path(temp)/"broken.rt"
        broken = SOURCE.read_text().replace("i < n }","i > n }")
        assert broken != SOURCE.read_text()
        path.write_text(broken)
        unguarded = run(path, True, 4)
        print("Violated requires, unproved worker", json.dumps(unguarded))
        assert unguarded["verdicts"] == rows[0]["preview"]["verdicts"]
        try:
            run(path, False, 4)
        except ModelError as err:
            if "worker failed" not in str(err):
                raise
            print("Violated requires, guarded worker stopped", err)
        else:
            raise AssertionError("violated contract went unchecked")
    Path("worker-comparison.json").write_text(json.dumps(dict(valid=rows, false_requires=unguarded),indent=2))


if __name__ == "__main__":
    main()
