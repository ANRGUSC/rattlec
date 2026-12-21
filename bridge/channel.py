"""Run the stateright-frontends channel conformance queries against Rattle transitions."""
from pathlib import Path
import sys

from bridge import Model

SOURCE = Path(__file__).with_suffix(".rt")


def properties():
    import stateright as sr

    def has(name):
        return lambda s: name in s.labels

    done = sr.atom("delivered", has("done"))
    send = sr.step("send", lambda s, a, t: a == "deliver")
    tautology = done | ~done
    operators = tautology.weak_until(done) & done.release(tautology)
    return [
        sr.invariant("safe", has("safe")),
        sr.reachable("backoff", has("backoff")),
        sr.invariant("lossless", lambda s: "backoff" not in s.labels),
        sr.ltl("live", done.eventually()),
        sr.ltl("weak", done.eventually(), sr.weak(send)),
        sr.ltl("strong", done.eventually(), sr.strong(send)),
        sr.ltl("response", (~done).leads_to(done)),
        sr.ltl("stable", done.always().eventually()),
        sr.ltl("recurs", done.eventually().always()),
        sr.ltl("first", send.next()),
        sr.ltl("until", (~done).until(done)),
        sr.ltl("operators", operators.implies(tautology).always()),
        sr.always_reachable("recover", has("done")),
    ]


def run(backend="stateright-tl", mode="Terminal", count="4", limit="0"):
    with Model(SOURCE, params=[int(count)], strict=True) as model:
        report = model.check(*properties(), backend=backend, mode=mode,
                             limits={"states": int(limit)}, timeout=30)
        graph = report.complete
        stats = (graph.states, graph.edges, graph.depth) if graph else (0, 0, 0)
        print(report.backend, *stats)
        for result in report.results:
            if result.trace is not None:
                model.replay(result.trace, mode)
            print(result.name, result.verdict, result.reason)


if __name__ == "__main__":
    run(*sys.argv[1:])
