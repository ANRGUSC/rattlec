# Checking an explicit Rattle model

The preview compiler builds a native worker containing your Rattle transitions, executable contracts and state labels. The [Stateright Frontends Python client](https://github.com/ANRGUSC/stateright-frontends/tree/0f71a036a204efaf4f9470151e1e750e59e365b8/python) interns snapshots, submits queries over `stateright/1` and replays returned traces against the live worker. The Rust checker explores the graph. Its verdict applies to the explicitly modeled transitions and chosen parameters. It does not establish equivalence with a separate implementation or provide a Rattle proof.

## Try the lossy channel

Run from the rattlec checkout on Linux with Python 3.11+, Git, Rust 1.90+ and Cargo. Use a trusted model and checker. The worker runs native code as your user.

```sh
git clone https://github.com/ANRGUSC/stateright-frontends.git ../stateright-frontends
SR=$(realpath ../stateright-frontends)
git -C "$SR" checkout 0f71a036a204efaf4f9470151e1e750e59e365b8
cargo build --locked --release --manifest-path "$SR/engine/Cargo.toml" --bin stateright-engine
export PYTHONPATH="$SR/python${PYTHONPATH:+:$PYTHONPATH}"
export PATH="$SR/engine/target/release:$PATH"
python -m bridge.channel stateright-tl Terminal 4
RATTLEC_REQUIRE_BRIDGE=1 python -m unittest tests.test_bridge -v
```

The driver accepts the same positional arguments as the upstream channel example, in order of backend, completion mode, packet count and state limit. For the optional second backend, build `engine-upstream/Cargo.toml` with `--bin stateright-upstream` and add its release directory to PATH. The tests automatically include it when available.

[The Rattle source](channel.rt) models a batch of four packets with nine possible states. A loss forces a retry. Delivery is enabled on alternating states along that cycle. In Terminal mode the expected weak-fairness verdict is **Violated**, while strong fairness for delivery yields **Verified**. In Tlc mode even strong fairness permits endless stuttering in backoff. A state limit of eight should make all thirteen properties **Inconclusive**. The tests call the pinned upstream conformance validator on both completion modes with no limit, an exact bound and a lower bound.

## Check a different protocol

Write a single `.rt` module exposing three functions. The adapter also accepts a Rust-dialect `.rs` module.

```rust
pub fn initial(params: &[i64]) -> Vec<Vec<i64>> {
    vec![vec![0, params[0]]]
}

pub fn next(s: &[i64], _params: &[i64]) -> Vec<(&'static str, Vec<i64>)> {
    if s[1] > 0 {
        vec![("transfer", vec![s[0] + 1, s[1] - 1])]
    } else {
        vec![]
    }
}

pub fn labels(s: &[i64], _params: &[i64]) -> Vec<&'static str> {
    if s[1] == 0 { vec!["done"] } else { vec![] }
}
```

Save the module as `transfer.rt`. Open the model as a context manager so the same worker handles every expansion and replay.

```python
import stateright as sr
from bridge import Model

with Model("transfer.rt", params=[4], strict=True) as model:
    done = sr.atom("done", lambda s: "done" in s.labels)
    report = model.check(
        sr.invariant("conserved", lambda s: sum(s.values) == 4),
        sr.ltl("finishes", done.eventually()),
        limits={"states": 100, "edges": 200},
        timeout=20,
    )
    for result in report.results:
        print(result.name, result.verdict, result.reason)
        if result.trace is not None:
            model.replay(result.trace, report.mode)
            print(result.trace.prefix, result.trace.cycle)
```

Each snapshot is an immutable tuple of signed 64-bit values plus a set of labels. Include all state affecting future behavior in the vector. Use deterministic callbacks and return all enabled actions in stable order. An empty vector of successors means a genuine dead end. Action and predicate names must be nonempty and free of control characters, commas and vertical bars. Reserve stdout for the worker's row transport.

The default callback deadline is five seconds per request. Pass `callback_timeout` to `Model` to change it. Worker panics, failed runtime checks, malformed rows and transport overflows abort checking. Requests are limited to 4,095 ASCII bytes before the newline and replies to 8 MiB. Use explicit graph and product limits for large models. A cutoff never counts as verification. The `strict=True` option passes `--strict` to the preview compiler to reject proof-only obligations.
