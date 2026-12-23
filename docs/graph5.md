# From Rattle executable MIR to Stateright-TL

Can a waiter run infinitely often and still never acquire the lock?
In [the spinlock example](../examples/starvation.rt), the greedy worker
can hold the lock every time the waiter tries. Strong scheduling fairness
alone allows this execution.

## Reproduce the counterexample

Use the [pinned compiler and library setup](mir.md) on Linux x86-64
with trusted single-file programs. Start with a fresh output directory.

```sh
python3 -m rattlec.analyze examples/starvation.rt --out-dir target/lock
python3 -m rattlec.extract target/lock/crate.rtb --names L W -o target/lock/graph.json
cargo build --locked --manifest-path model-checker/Cargo.toml
check=model-checker/target/debug/rattlec-check
"$check" target/lock/graph.json --response req_W grant_W --fair strong > target/lock/report.json
"$check" target/lock/graph.json --response req_W grant_W --fair strong --replay target/lock/report.json
"$check" target/lock/graph.json --response req_W grant_W --fair strong --strong-action acquire_W
```

The first two checker commands exit 1 for a violation. The third exits 0.
Its extra assumption requires an infinitely often enabled acquisition
to succeed infinitely often. Replay follows transitions on the saved graph.
See [checker options](../model-checker/README.md).

| [Hosted check](https://github.com/ANRGUSC/rattlec/actions/runs/51149947490) | States / edges | Result |
| --- | ---: | --- |
| Waiter eventually acquires, weak or strong scheduling | 36 / 60 | Violated, replayed |
| Same with strong acquisition fairness | 36 / 60 | Verified |
| [CAS retry](../examples/livelock.rt) eventually returns, strong scheduling | 72 / 128 | Violated, replayed |
| CAS retry with a two-state cutoff | 2 / 1 | Inconclusive |

Counts precede terminal completion. A verdict applies to the supplied
finite model at the selected bounds. A state cutoff leaves the graph
incomplete and prevents a conclusive verdict.

## How the extractor chooses workers

The extractor decodes the [executable MIR](mir4.md) without consulting
source. It follows the root main function's single std::thread::join
through two capture-free closures to zero-argument workers. Each shared
operation consumes a scheduling step, including a failed compare-exchange.
Edges carry the function ID and artifact byte offset. The output records
the compiler ID, artifact digest, harness and bounds.

Use an explicit harness to bypass main. For example, the
[sequential example](../examples/atomic_steps.rt) supplies a worker
that we can instantiate three times.

```sh
python3 -m rattlec.analyze examples/atomic_steps.rt --out-dir target/steps
python3 -m rattlec.extract target/steps/crate.rtb --workers bump bump bump -o target/steps/three.json
```

This harness has eight states and twelve edges. X ends at three.
It describes the chosen experiment, independent of the sequential main.

## Scope and validation

Shared data consists of static SeqCst AtomicU32 words. Supported operations
include load, store, swap, fetch-add and compare-exchange. The extractor
rejects weaker orderings, captured closures, unsupported calls and unsupported
control flow. All word values and additions use the selected modulus
(default four). This can hide strict arithmetic overflow even at modulus
2^32. The graph omits runtime failures, contracts and weak memory behavior.

The [matrix](../tools/mir_matrix.py) pairs 15 routines in all 105 unordered
combinations. It includes the 25 original programs and 80 generated programs.
At moduli 2, 4 and 8, all 315 MIR graphs matched the
[handwritten tables](../tools/check_graphs.py) under a rooted bijection
preserving shared words, propositions, enabled workers, actions and
destinations. This is a synthetic regression suite, with no held-out sample.

```sh
python3 -m tools.analysis_samples
RATTLEC_MIR_SAMPLES=target/analysis python3 -m unittest discover -s tests -p 'test_graph5*.py' -v
python3 -m tools.check_demos --mir-samples target/analysis
```

Inspect `target/analysis/matrix.json` for counts and artifact hashes and
`target/analysis/reports/` for graphs and replayable reports.
