# Offline compatibility sample

From the repository root, run the native compiler on the frozen fixtures.

```sh
python fixtures/compatibility.py -o compatibility.json
```

The report lists every case and its outcome. The command exits nonzero for any mismatch, compiler failure or timeout. It does not invoke the official Rattle proof compiler. The expected outputs and negative diagnostics are regression checks. Use the [differential runner](differential.md) for fresh comparisons with a real Rattle executable.

| Group | Input | Check |
| --- | --- | --- |
| first_programs | 25 complete Rust-dialect programs | Exact upstream stdout, 19 clean exits and 6 expected panics |
| programs | 8 complete source files including generic ghost imports, contracts and scoped threads | Exit code and exact stdout |
| errors | 3 invalid source files | Rejection with a matching move, loan or iterator type diagnostic |
| diverse | 100 scalar functions in a single generated driver | 16 reference outputs per function, 1,600 comparisons total |

The fast compiler must actually produce and run each executable. The negative files must fail compilation for a relevant reason. Six intentional panics in the first group exercise indexing, checked arithmetic and an unsuccessful unwrap. A nonzero exit by itself cannot pass a panic test. The driver uses a separate temporary directory for each build. Each case has a 90-second compile budget and a 10-second run budget.

`python -m unittest tests.test_corpus -v` also tests early-return postconditions and bad preconditions. With no rustc it checks source loading, erasure and runtime adaptation only, and marks native tests skipped.

## Provenance

[Anthropic Rattle at 3237c14](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests) is the source of [the Apache-2.0 fixtures](../fixtures/upstream/). That folder contains the upstream license and notice. File names below are relative to the upstream `rattle/tests` directory.

- `first_programs.json` packages each `first_programs/<name>/src/main.rt` and `expected.txt` as strings. Panic flags follow the upstream first_programs README. This sample measures Rust-dialect compatibility. Those sources do not exercise AnTT contracts.
- `hello.rt`, `importing.rt`, `macros.rt`, `forks.rt` and `triples.rt` come from `programs/<name>/src/main.rt`. `frugal.rt` comes from `programs/allowing/frugal/src/main.rt`. `never.rt` comes from `programs/reports/never/src/main.rt`. `mutex.rs` comes from `programs/mutex/src/main.rs`. Exit and stdout expectations follow their code and the upstream programs README. Ghost predicates in importing and general triples in triples remain proof-only.
- The negative fixtures come from `errors/bindings/moved_where.rt`, `errors/lifetimes/downcasts.rs` and `errors/iteration.rt`. The test appends an empty main so a missing entry point cannot cause a false pass. Rust diagnostic codes E0382, E0499 and E0277 respectively cover one representative error per file. The test makes no claim about every error in these files.

ANRGUSC Rattle2Rust (private source revision `e0c58f13bd4415bad724020a50d01629f1d71a6c`) supplies the six [BSD-3-Clause source files](../fixtures/diverse/) from `diverse/src`. The only source change is an explicit `u32` suffix on the literal receiver of `32.wrapping_add(read)` in `buffers.rt`, to resolve Rust method lookup. These are bounded embedded computations. Testing their outputs says nothing about full firmware, peripherals or equivalence to the C libraries they reference.

The vector table contains 16 fixed triples of unsigned 32-bit words in its header. Each function consumes the first one, two or three words according to its arity. The rows contain expected outputs computed from Rattle2Rust's separate mathematical contracts in `diverse/specifications.py` with Z3. The test compares every result with the table, without installing Z3. Running the tests requires no private checkout. To regenerate the table with access to the original repository, use a pinned sibling checkout of Rattle2Rust and Python with `z3-solver` installed.

```sh
PYTHONPATH=../rattle2rust/diverse python fixtures/diverse/regenerate.py > /tmp/rattlec-vectors.tsv
diff -u fixtures/diverse/vectors.tsv /tmp/rattlec-vectors.tsv
```
