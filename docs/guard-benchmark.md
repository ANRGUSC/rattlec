# Does the guarded preview catch a broken contract?

At a module boundary, separate a bad call from a bad implementation. Suppose
a sender passes a byte count of 9 alongside an 8-byte slice. The callee
requires `count ≤ buf.len()`. An entry failure identifies the caller's bad
argument even if the body never indexes the slice. If a counter operation
promises `n.new ≡ n.old + 1` but increments twice, the caller supplied a valid
counter. The return check identifies the faulty implementation instead.
Both examples occur in this benchmark.

## Run

From the repository root on Linux with Python 3.11+ and stable Rust installed,

```sh
python3 -m unittest tests.test_guard_benchmark -v
ulimit -c 0
python3 -m tools.guard_benchmark --jobs 2 --out target/guard-benchmark.json
```

The [generator](../tools/guard_benchmark.py) emits 400 independent source
files. The [fixture runner](../fixtures/compatibility.py) builds each file
with the preview compiler and executes each binary in a fresh temporary
directory. No upstream installation is needed. The
[workflow](../.github/workflows/guard-benchmark.yml) retains the report with
per-source hashes, outcomes and failure diagnostics. The
[test](../tests/test_guard_benchmark.py) pins a digest of all source bytes,
case names, expected exit codes and guard diagnostics. It also checks that
strict lowering inserts the expected executable assertion in every case.

| Mutation site | Five families | Faults | Valid controls |
| --- | --- | ---: | ---: |
| Caller | Exclusive bound, tuple ordering, window, stride, slice length | 100 | 100 |
| Implementation | Increment, scale, early return, tuple sum, mutable snapshot | 100 | 100 |

Each family has 20 input values. Each pair keeps the contract fixed and
changes one argument or one expression. A detection requires a nonzero
exit with the expected entry or return diagnostic and line number. Controls
must return their expected byte with empty stdout and stderr. A compiler
rejection, timeout, unrelated panic, or wrong guard fails the run. Count
`detected / 200` and `false_alarm / 200` separately and disclose any
`error` rows before interpreting either figure.

## Scope

This benchmark measures selected executable predicates in the native
preview. The 20 inputs per family share a template. They cannot establish
broad language support or real-world defect prevalence. Proof-only
clauses and paths that never execute remain outside this experiment. For
paired upstream runs see the [separate CLI comparison](comparison.md).
