# Check shared state and replay a counterexample on native threads

A worker loads X, then stores the saved value plus one. A second worker
increments X twice. The final value can be one, two or three. To see how
a write gets lost, start with the [pinned setup](mir.md) on x86-64 Linux
and a trusted checkout. Use a fresh output directory.

```sh
cargo build --locked --manifest-path model-checker/Cargo.toml
d=target/lost
python3 -m rattlec.analyze examples/interleavings/split_pair.rt --out-dir "$d"
python3 -m rattlec.extract "$d/crate.rtb" -o "$d/graph.json" \
    --invariant 'X ≤ 3' --ensures 'X ≡ 3'
model-checker/target/debug/rattlec-check "$d/graph.json" --always contracts_ok > "$d/report.json"
```

The last command should exit 1 and save a violation. Exit 0 means verified
on the supplied model. Exit 2 means invalid input or inconclusive.
Replay the saved counterexample from the same directory.

```sh
python3 -m rattlec.replay "$d/source.rt" "$d/graph.json" "$d/report.json"
```

For example, the split worker loads zero, the other worker increments X to
one, the split worker stores one, and the other worker increments X to two.
Changing the input to [ticket_pair](../examples/interleavings/ticket_pair.rt)
and using a fresh output directory gives three on every completed schedule.

## What a contract means here

The user supplies model predicates explicitly. The [runtime expression
compiler](guards5.md) evaluates them on snapshots of uppercase shared
AtomicU32 words using rustc. Repeat either option to add more clauses.

- An invariant holds initially and after every modeled operation.
- A postcondition applies when all workers return. At least one such state
  must be reachable. Check termination separately, since other schedules
  can run forever.
- The graph exposes invariant_0, ensures_0 and subsequent numbered propositions.
  contracts_ok combines all applicable clauses. The checker evaluates
  --always without fairness filters. Unknown variables, incomplete graphs
  and evaluation errors prevent a contract verdict.

The graph uses the selected modulus (default four). Contract expressions
operate on those reduced values using the preview arithmetic rules.
Source-level AnTT obligations remain separate.

## What native replay establishes

Use trusted inputs only. Replay compiles and executes the Rust-compatible
worker bodies with a scheduler around their SeqCst atomic operations.
It checks the source and artifact against the build metadata, reconstructs
the graph, and asks SRTL to validate the saved trace. Two native threads
then follow the schedule. Replay compares the worker, operation, target
and shared words after each step. A terminal self-loop is synthetic and
requires no native operation.

The harness currently expects the two named workers, imports and main
signature used in the examples. The terminal check requires exact word
values. A smaller abstract modulus may produce a witness that fails this
comparison. The scheduler changes timing and the executable is a Rust
preview. Replay does not establish equivalence to all upstream executions.

## Starvation and livelock

After building the checker above, run the following from a clean checkout
with the upstream libraries prepared.

```sh
python3 -m tools.analysis_samples
python3 -m tools.check_demos --mir-samples target/analysis
for name in starvation livelock; do
    stem="target/analysis/reports/$name-strong-10000"
    python3 -m rattlec.replay "target/analysis/$name/source.rt" "$stem.json" "$stem.report.json" --cycles 3
done
python3 -m tools.native_matrix target/analysis
```

The cycle option accepts 1–64 repetitions. It compares full operation
identities and projects native snapshots to the model modulus while
retaining raw values. A match reproduces a finite prefix of the reported
behavior. Only the bounded graph checker reasons about infinite schedules.

The [native matrix](../tools/native_matrix.py) checks all 105 synthetic
pairs at full 32-bit width. It runs each schedule in a fresh process.
503 schedules terminate by step six. Another 725 prefixes stop at step six.
The 55 pairs with two operations per worker also have an independent
enumeration of all six orderings each. The suite rejects missing choices
before the bound. See [MIR extraction](graph5.md) for the separate 315
comparisons against handwritten transition tables.
