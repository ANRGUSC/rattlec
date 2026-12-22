# Finite checks at function boundaries

A buffer update can promise that **every byte increased by one**. Checking the
length alone misses a skipped element. In this preview example, the first
predicate excludes overflow and the second compares each output byte with
its entry value.

```rust
fn bump(xs: &mut [u8])
    requires { (i : ℕ) → i < length xs.old → xs.old[i] < 255 }
    ensures { ∀ i < length xs.old → xs.new[i] ≡ xs.old[i] + 1 }
{
    for x in xs.iter_mut() { *x += 1; }
}
```

These checks run in the Rust preview, including optimized builds. The
`∀`, `∃`, bracket indexing, `old(...)` and function `invariant` forms
are preview conveniences. Acceptance by the upstream proof compiler is
a separate question.

| Predicate | Check |
| --- | --- |
| `(i : ℕ) → i < n → P` or `∀ i < n → P` | Every natural below the exclusive bound satisfies P. An empty range passes. |
| `∃ i < n, P` | At least one natural below the bound satisfies P. An empty range fails. |
| `(n : ℕ) → result ≡ Some n → n < 10` | Match a returned Option with an unsigned integer payload. None passes by implication. The same pattern supports Ok and Err for Result. |
| `ensures { x.new > old(x) }` | Read a stable mutable reference at normal return and compare with its entry value. `old(x)` also works for scalar parameters, tuple fields and `old(v.len())`. |
| `invariant small { x < 9 }` | Check a stable parameter at entry and each normal return. A mutable reference reads its current referent at each boundary. |

Parenthesize a quantified expression when composing it with another
predicate. Its body extends to the end of the enclosing expression.
A binder cannot shadow a parameter. Nested quantifiers, implicit bounds,
arbitrary calls and unrecognized constructors stay proof-only. An invariant
cannot use result, explicit old/new states or rebindable parameters.
It makes no assertion about intermediate states, loops, unwinding,
cancellation or IO. The upstream effect clause `always` stays proof-only.

## Costs and failure modes

An index must be natural and fit usize. Indexed sequences are slices,
arrays and Vecs of primitive integers or bool. A postcondition reading
an entry sequence copies it before the body, even when the check later
short-circuits. Repeated reads of the same sequence share one copy within
a clause. A length alone copies just a number. The index expression runs
when the predicate is evaluated. Use `xs.old[i]` for a mutable slice.

Each copied sequence and each evaluated range has a 65,536-element limit.
A larger input triggers a diagnostic without truncating the obligation.
Index errors and resource limits have their own source-line messages.
They do not establish that a predicate is false. Sequence copies require
allocation. Rust still checks generated types, moves and borrows.

Runtime records carry a `guard` object with `site`, `snapshots` and
`quantifiers`. Counts describe one clause and count an invariant's syntax
once. A proof-only row gives a reason when parsing fails. Pass `--strict`
to reject such obligations before building. Successful execution covers
only the paths and inputs exercised.

Run `python -m unittest tests.test_guard5 tests.test_contracts tests.test_guard_benchmark`
from the repository root. The [boundary tests](../tests/test_guard5.py)
build one optimized Rust binary and run valid controls and fourteen separate
failure cases, checking the diagnostic and line for each. Five failures
exercise resource, arithmetic or indexing errors. The other nine violate predicates.
The [400-case benchmark](guard-benchmark.md) remains a separate experiment.

Natural constants also accept hexadecimal digits with single underscores
between groups. Powers use checked u128 arithmetic with a u32 exponent.
`usize_bits` uses the Rust target width. Exponent conversion or arithmetic
overflow stops execution even in release builds.

## Static census of the original 463 eligible entry paths

The [entry list](inventory.md) fixes the sample. The census parses only
each listed main file, including aliases, with the preview frontend. It
does not expand modules or macros, resolve cfg, run programs or measure
executed branches. It counts every classified clause, including multiple
clauses on one line. A parse error stays visible against the full 463.

| Classification | e546ad6 | 69056f2 |
| --- | ---: | ---: |
| Runtime requires | 35 / 120 | 40 / 120 |
| Runtime ensures | 145 / 311 | 158 / 311 |
| Proof-only requires or ensures | 251 | 233 |
| Other proof-only effect or spec clauses | 162 | 162 |
| Entries containing at least one runtime predicate | 69 | 69 |
| Entry parse errors | 0 | 0 |

All 18 gains occurred in seven files that already had checks. No previously
classified clause disappeared or lost runtime status. Nine additions
check Rust reference bodies of assembly functions. They tell us nothing
about machine instructions. The other additions include the vectored
reader's Ok payload bound. All seven files passed `python -m rattlec check`
on both revisions with rustc 1.100.1. Those type checks do not show how
often the new assertions execute.

Reproduce from the updated repository with the pinned Rattle workspace
in `RATTLE_ROOT` and the baseline commit available locally. Both reports
include hashes and per-clause records. The comparison rejects changed inputs.

```sh
base=$(mktemp -d)
git worktree add --detach "$base" e546ad6
PYTHONPATH="$base" python -s tools/guard_census.py "$RATTLE_ROOT" --out target/census-base.json
git worktree remove "$base"
python -m tools.guard_census "$RATTLE_ROOT" --out target/census-next.json --compare target/census-base.json
```
