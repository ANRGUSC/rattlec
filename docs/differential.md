# Preview compiler tests and differential checks

Run from the repository root on x86-64 Linux with Python 3.11+ and Rust installed. Programs execute as your user with stdin closed, in fresh working directories. **Use a disposable sandbox for the corpus**, particularly S2. Neither the timeout nor the separate working directories isolate untrusted programs.

## Quick checks

```sh
python -m unittest discover -s tests -p test_differential.py
python -m tools.differential --fast-only --suites S1 S2 S3 S4
python -m tools.differential --fast-only --suites S5 S6 --repeats 10 --seed 42 --fuzz 30
```

The first command tests the harness, including simulated compiler failures. The next two compile the built-in fixtures and compare with expected exits or rejections. These runs report **smoke** and provide no evidence of agreement with the official Rattle compiler. For nightly Rust with Polonius enabled, set `RATTLEC_POLONIUS=1` in the preview environment.

## Oracle comparison

Follow [the proof runner setup](proof.md) first. Use a clean, trusted checkout of [the pinned revision](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56). The harness checks HEAD. This check cannot establish whether a checkout has local changes or how the binary was built.

```sh
export RATTLE_ROOT=/path/to/anthropics/rattle/rattle
python -m tools.differential --suites S1 S2 S3 S4 --limit 2 --out target/diff
python -m tools.differential --suites S5 S6 --repeats 20 --fuzz 100 --seed 79
```

Omit `--limit` to run all discovered upstream cases. The limit applies separately to the upstream inputs of each suite, leaving the built-in cases intact. The default limits are 600 seconds per compiler invocation and 5 seconds per program run. Adjust them with `--timeout` and `--run-timeout`.

| Suite | Inputs | Comparison and limits |
| --- | --- | --- |
| S1 | Contracts plus discovered `src/main.rt` and `src/main.rs` under `tests/programs`, `tests/first_programs`, `examples` | Require acceptance and matching behavior. Direct upstream `program_test` crates use their Bazel targets. Other packages use the standalone proof runner with limited dependencies. |
| S2 | The same programs copied into a scratch tree, keeping only runtime sources and removing lexed contract clauses | Compare against official `build --unproved`. Keep ghost syntax and attributes. A fast rejection of an officially accepted case, or divergent fast panic, is flagged for review. |
| S3 | Conditional loans, two-phase borrows, a borrowing closure returned as static, overlapping mutable loans and a pinned local escape | Require matching acceptance or rejection. A rejection can occur before borrow checking. The harness makes no claim that both compilers rejected for the same reason. |
| S4 | Generated syntax, type, mutability and resolution errors, plus upstream `tests/errors` fixtures with a matching `.stderr` | Require rejection. Upstream fragments use the presence of a checked-in diagnostic as a negative baseline. They are reported separately from live comparisons because their original driver can supply extra dependencies. |
| S5 | Atomic counter and upstream counter, dekker, mutex and queue where present | Compare sets of observed outcomes across repeated runs. Testing samples schedules. No exhaustive exploration or Stateright extraction runs here. |
| S6 | Seeded bounded u8 expressions in scalar, borrowed and scoped-thread contexts | Compare compiler verdicts, runtime observations and expected result. Save the input plus a reduced case using expression folding and line deletion, preserving the failure category within the `--minimize` attempt budget. |

The runtime comparison uses exit status, SHA-256 of stdout and stderr class (empty, panic text in the first 4 KiB, or other). No per-program argument, fixture input, network or environment setup from upstream test scripts is replicated. Multi-crate examples and unsafe programs can exceed preview support. In particular, the preview's default unsafe rejection can fail positive cases. Expect gaps until the reported cases are resolved.

## Interpreting a run

Each run prints its own `report.json` path under the output directory. The report contains per-suite counts, every case and the location of its logs, runtime outputs and any reduced reproducer. Outcomes are `pass` for live comparisons, `baseline` for negative fixtures, `smoke` for preview-only tests, and `review` for S2 divergences needing manual classification. A `review` does **not** certify that the input had undefined behavior.

The process exits nonzero for a mismatch, error, timeout, unexpected signal or missing required oracle. A toolchain failure cannot count as a successful negative check. Review S2 flags separately. A full run may use substantial disk space because the report preserves executable artifacts.
