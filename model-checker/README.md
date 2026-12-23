# Checking extracted Rattle graphs

This Rust binary checks the **finite graph supplied to it**. Reachability and
fairness apply to that model and its chosen bounds. The checker does not prove
the extraction correct or certify executions of the source program. Build with
Rust 1.90 or later. Cargo fetches the pinned
[Stateright-TL revision](https://github.com/ANRGUSC/stateright-tl/tree/8920979aa6c1f5d500f50162085caa7575460188)
with its `temporal` feature. From the repository root run

```sh
cargo test --manifest-path model-checker/Cargo.toml
cargo build --manifest-path model-checker/Cargo.toml
check=model-checker/target/debug/rattlec-check
"$check" lock.json --response req_W grant_W --fair strong > lasso.json
"$check" lock.json --response req_W grant_W --fair strong --replay lasso.json
"$check" lock.json --response req_W grant_W --fair strong --strong-action acquire_W
"$check" retries.json --eventually done_A --fair strong
```

Each invocation emits one JSON object. Exit 0 means `Verified`, 1 means
`Violated` with a replayed counterexample, and 2 means `Inconclusive` or
invalid input. A build failure or interrupted process gives no verdict.

- `--eventually P` requires P at least once, including the initial state.
- `--response P Q` requires each P to be followed by Q, possibly immediately.
  `request_reachable` flags a response that could hold vacuously.
- `--fair weak` is the default. Each continuously enabled thread must run
  infinitely often. `strong` also covers threads enabled infinitely often.
  `none` removes scheduling assumptions. Each thread gets a separate class.
- Each `--strong-action NAME` adds a class for all real edges named NAME.
  Give actions distinct names to distinguish different threads' successes.
  A scheduled but unsuccessful retry still counts as a scheduling step.
- Terminal states have a synthetic self-loop. Other states have only the
  transitions in the graph. Every violation is checked for connectivity,
  replay, fair scheduling and falsity of the requested formula. `--replay`
  rechecks a saved report's raw `trace` under the supplied arguments. It
  validates that lasso on the graph, without running the native program.

Use `--always contracts_ok` on [contract-labeled graphs](../docs/campaign6.md) to check every reachable state without fairness filters.

## Input

State IDs are zero-based indices into `states`. Edge order matters for replay.
Keep the original graph and its extraction parameters with the report.

```json
{
  "initial": 0, "complete": true, "threads": ["A"],
  "states": [
    {"label": "pending", "props": []},
    {"label": "finished", "props": ["done_A"]}
  ],
  "edges": [{"from": 0, "to": 1, "thread": "A", "action": "finish_A"}]
}
```

An optional `propositions` list can declare labels that are false everywhere.
Unknown propositions and action names are rejected. A cutoff must set
`complete` to false. Graph stats include terminal self-loops. The raw `trace`
uses Stateright's reachable-state numbering and local outgoing slots. The
rendered `prefix` and `cycle` include the original state IDs, labels and global
edge indices. A synthetic step has null `edge` and `thread`.
