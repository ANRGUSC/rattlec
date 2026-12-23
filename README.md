# rattlec

**Research preview** · [Check a Rattle model](bridge/README.md) · [Extract the atomic examples and replay counterexamples](docs/stateright.md)

A development compiler for a subset of [Rattle](https://github.com/anthropics/rattle).
Build a native preview, catch a bad precondition at the call, and run the
official proof build on the original crate in parallel. **Only the official
executable can carry a Rattle verdict.** This project is independent of Anthropic.

## Check a program

- [Check shared-state contracts and replay on native threads](docs/campaign6.md) to reproduce a lost update, starvation or livelock.

- [Runtime guards](docs/guards5.md) compare entry and return values, including
  snapshots of byte buffers. The preview can instrument 198 of 431 entry-file
  preconditions and postconditions in the frozen corpus, up from 180.
- [Inspect executable MIR](docs/mir4.md) to see control flow, calls and types.
  The analyzer saves source contracts separately because upstream erases them.
- [Check progress with Stateright-TL](docs/graph5.md) to find and replay a
  schedule where a waiter runs forever without acquiring a lock. The extractor
  supports a bounded subset of sequentially consistent atomic operations.

## Can three increments leave the counter at one?

Yes. In [this Rattle program](examples/interleavings/split_pair.rt), one worker
loads zero. A second worker increments the counter twice. The first worker
then writes its stale result, one. Running the program once could easily miss
this schedule.

The [regression](tests/test_graph_matrix.py) extracts a bounded graph directly
from the two worker routines. It finds final counts of 1, 2 and 3. Change
the first worker to [an atomic increment](examples/interleavings/ticket_pair.rt)
and only 3 remains. Run the comparison from the repository root with Python 3.11+.

```sh
python3 -m unittest tests.test_graph_matrix.GraphMatrix.test_split_increment_can_lose_both_concurrent_updates -v
```

This test uses the built-in graph explorer with sequentially consistent atomics
and arithmetic modulo four. For temporal properties and replay, try the
[Stateright examples](docs/stateright.md). For explicit models you can also
use the [experimental Rattle frontend in Stateright-frontends](https://github.com/ANRGUSC/stateright-frontends/tree/main/rattle)
with the official unproved compiler alone.

## When should a team enable checks?

Use upstream `--unproved` for quick iteration. Enable the guarded preview in
integration tests when two components disagree about their interface. In
[paired runs](docs/comparison.md), the upstream executable returned 11 for
an input required to be below 10. The preview stopped at the caller's
mistake. When an implementation promised 8 and returned 7, the preview
flagged the callee instead. Narrowing 300 to a byte produced 44 upstream
and trapped in the preview. Imagine a packet length silently shrinking
before it reaches a queue.

These are synthetic cases. Guards only check supported expressions on paths
you run. They cannot establish correctness or predict real defect rates.
The [compatibility sample](docs/corpus.md) covers 33 positive programs,
three negative files and 100 scalar functions. No language-wide coverage
percentage has been established.

## License

Original rattlec code is [BSD-3-Clause](LICENSE). The bundled
[upstream](fixtures/upstream/) and [embedded](fixtures/diverse/) samples
retain their own licenses and notices. See [provenance](docs/corpus.md).

## Compatibility and model checking

**Hybrid execution matched 455 of 463 programs (98.27%)** in the
[measured run](https://github.com/ANRGUSC/rattlec/actions/runs/51149947528).
The [original inventory](docs/inventory.md) found 620 entry points. We keep
the same 463 that ran cleanly under pinned upstream Rattle in every comparison.

| Mode | Exact matches | When to use it |
| --- | ---: | --- |
| [First campaign](docs/inventory.md) | 293 (63.28%) | Historical baseline |
| [Guarded preview](docs/campaign2.md) | 347 (74.95%) | Catch supported contract violations during tests |
| [Unchecked native](docs/campaign2.md) | 403 (87.04%) | Try trusted code with the independent compiler |
| [Hybrid MIR](docs/mir.md) | 455 (98.27%) | Run more trusted programs with upstream Rattle installed |

The [paired inventory](https://github.com/ANRGUSC/rattlec/actions/runs/51149947526)
recorded one fewer match in each native mode than the [earlier run](docs/campaign2.md#hosted-results).
Both changes came from `printers`, a threaded program whose stdout varied.
The [hybrid result](docs/mir.md#results) includes upstream compilation.
These scores describe execution on the frozen inputs. Model extraction and
runtime guard support have separate tests.

| Experiment | Observed result |
| --- | --- |
| [Contract mutations](docs/guard-benchmark.md) | 200 faults caught and 200 clean controls across ten synthetic families |
| [Differential testing](docs/batched.md) | 10,000 byte expressions agreed with upstream unproved execution and a Python reference |
| [MIR interleavings](docs/graph5.md) | 105 synthetic worker pairs at three bounds matched all 315 reference graphs |
| [Bounded queue](examples/bounded_queue.rt) | Four producers and three consumers delivered 256 distinct messages exactly once in native testing |

These experiments have different denominators. The queue test samples real
schedules. The graph checks exhaust bounded models of sequentially consistent
atomics. Neither demonstrates general extraction of threaded Rattle programs.

## Experimental MIR backend

[Build with the staged Rattle MIR backend](docs/mir.md) to try programs
outside the native subset. The opt-in hybrid driver uses upstream MIR on
native compatibility build rejection. It requires a prepared Rattle toolchain.
Upstream-backed executions are reported separately and have no preview guards.

## First run

Use x86-64 Linux, Python 3.11+, a linker and stable Rust. From a checkout, no
Python dependencies or Rattle bootstrap are needed for the preview.

```sh
python3 -m rattlec run examples/threads.rt
# locked=100 atomic=100 combined=200
python3 -m rattlec build examples/increment.rt --mir -o target/increment
target/increment
python3 -m rattlec run examples/bad_contract.rt   # intentional precondition trap
python3 -m rattlec check examples/borrow_error.rt # intentional overlapping loans
```

Install with `python3 -m pip install .` in a virtual environment to use
`rattlec` anywhere. Use trusted source only. The binaries have normal host privileges.

| Command | Result |
| --- | --- |
| `rattlec emit FILE` | Generated Rust and JSON notes. No Rust checks yet. |
| `rattlec check FILE` | Type, ownership and borrow checks as a library. An entry point is optional. |
| `rattlec build FILE -o PATH` | Native executable. Add `--mir` for rustc textual MIR or `--release` to optimize while preserving guards. |
| `rattlec run FILE -- ARGS` | Run the preview as soon as it links. A byte returned by main is the process exit status. |
| `rattlec test FILE` | Compile and execute a Rust test harness, including erased Rattle test bodies. |
| `rattlec build FILE --unproved` | Use the upstream CLI without runtime contracts. Requires prepared library interfaces. Writes `unproved.json`. |
| `rattlec prove FILE` | Request only the official proof build. |
| `rattlec run FILE --prove` | Start both builds, run the preview without waiting for proof, then wait for the proof verdict. |

Use a .rt or .rs file, or a directory with a main or lib under src/.
Override `target/rattlec/<stem>/` with `--out-dir`. Use distinct directories
for concurrent invocations. Check the latest `preview.json` for status, input
hashes, generated source and line-numbered obligations before consuming output.
A failed rebuild can leave a previous binary on disk. A build rejection exits
1, a missing preview tool exits 2, and a requested proof failure or missing
proof tool exits 3. Program exit codes can overlap these numbers.

## What the two paths check

Rattle's own [unproved build](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md#building-without-proofs)
skips proofs. It is an important baseline. The preview adds executable guards
and independent Rust diagnostics. There is no general speedup or safety theorem.

The frontend tokenizes Rattle and opaque AnTT blocks, records annotations,
erases ghost material, and rewrites the supported standard-library calls.
Rust then parses and lowers the remaining program to HIR and MIR, checks moves,
loans and lifetimes, and generates machine code through LLVM. The default is
Rust's standard borrow checker. For experimental Polonius, install nightly via
`rustup toolchain install nightly --profile minimal` and pass `--polonius`.
The compiler uses rustc's MIR and backend instead of maintaining a second
general-purpose MIR implementation.

- The preview never traverses proofs, lemmas or specs. It checks supported
  `requires` on entry and `ensures` on normal return, including early returns.
  The fragment covers scalar comparisons, bounded arithmetic, logic, lengths,
  selected tuple fields and pre-state snapshots. A failure aborts a normal build.
- Overflow, division, shifts and indexing retain Rust's checks. Recognized
  primitive integer casts in plain Rattle use checked conversions. Some complex
  operands need parentheses or a local binding. The Rust dialect keeps Rust casts.
- Untranslated clauses get a proof-only diagnostic. `--strict` rejects these.
  Annotations such as `#[total]` are metadata. They establish no termination
  claim. Unsafe source is rejected unless `--allow-unsafe` explicitly permits
  it, with no checks of pointer provenance or user-written unsafe implementations.
- This is a subset. Rattle linearity, pinning, custom layouts, lock levels,
  ghost invariants, all macro expansions and general AnTT are outside the
  guarantee. Plain floating-point syntax is restricted. Rust's type checker
  can reject Rattle programs and accept programs rejected by Rattle. Use the
  [runtime guide](docs/runtime.md) for threading and standard library differences.

## Reproduce the evidence

```sh
python3 -m unittest discover -v
python3 fixtures/compatibility.py -o target/compatibility.json
python3 -m tools.differential --fast-only --suites S1 S2 S3 S4 S5 S6
python3 -m tools.compare --preview-only
```

The [corpus](docs/corpus.md) separates Rust-dialect examples, Rattle contracts,
negative inputs and 1,600 bounded comparisons across 100 embedded functions.
The [differential harness](docs/differential.md) separates smoke tests from
live comparisons. See [proof setup](docs/proof.md) for the pinned compiler,
then run `python3 -m tools.compare` for the same-source comparison.
[The oracle workflow](.github/workflows/oracle.yml) uses a pinned community
bootstrap of upstream, checks its digest, and builds library interfaces from
the pinned checkout. Both build paths use the same source revision. Review
the trust assumptions before relying on any result.

### Experimental unchecked native compatibility

Use `--compatibility` only for trusted code on a disposable environment. It
enables unsafe source, native casts and floating point without non-NaN proof,
and may enable unstable Rust features in the generated crate. No safety or proof
claim applies. It does not use the upstream compiler as a fallback. It cannot
be combined with `--strict`, `--prove`, or `--unproved`, and its build report
is `compatibility.json`, separate from `preview.json`. The [inventory
documentation](docs/inventory.md#explicit-experimental-native-compatibility)
describes its separately reported score.

The backend uses Rust edition 2024 by default to reflect Rattle's dialect
temporary lifetimes and let chains. It selects 2021 for unescaped `gen` names
or retries when rustc specifically rejects older implicit-reference pattern
bindings. This is an approximation of mixed Rattle dialect semantics, not a
full edition emulator. Use `--edition 2021` or `--edition 2024` to override
that choice; the actual edition is recorded in the build report.
