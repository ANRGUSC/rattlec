# Batched S6 differential tests

From a checkout with the [pinned upstream compiler](proof.md) and its unproved
library interfaces prepared, run the following in an isolated Linux environment.

```sh
python3 -m unittest tests.test_batched -v
python3 -m tools.batched --seed 7919 --count 10000 --batch 200 --out target/batched
```

The [workflow](../.github/workflows/batched.yml) verifies the upstream compiler
digest. The Python launcher verifies the checkout revision. Both compilers
receive identical source files. Each of the 50 batches produces a preview
binary and an upstream unproved binary. Each prints an ordered list of case
IDs and decimal results. A match requires both executables to exit successfully
with empty stderr and both results to match the generator's Python evaluation.
The unit tests independently evaluate all expressions through Python's AST.

The sampler reuses the [S6 grammar](../tools/corpus.py), discards duplicate
expression strings and assigns contexts in round-robin order. The default
run includes 3,334 scalar calls, 3,333 borrowed calls and 3,333 calls with a
scoped fork/join. Expressions use addition, XOR and OR on small unsigned
values and cannot overflow a byte. Each context shares a helper across many
calls. This tests 10,000 expressions, with repeated runtime values and
potential constant folding. It provides no estimate of overall compiler
coverage, contract checking, race freedom or proof correctness.

## Reproduce a discrepancy

Use a fresh output directory per run. The artifact contains the full input
manifest in `cases.json`, incremental progress in `report.json` and sources
for failed batches in `failed-<start>.rt`. A compiler failure, timeout,
abnormal exit or missing output invalidates the affected batch. A first-batch
execution error stops the run. Always compare `matched` with `requested` and
check the process exit status. For a smaller reproducer, rerun with the same
seed and `--case` set to the failing zero-based ID, using a fresh
output directory. Changing the batch size also changes the surrounding code
and may alter a compiler failure.
