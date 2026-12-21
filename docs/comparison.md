# Which build should I use?

For frequent compiles on a machine with a prepared Rattle installation, the
upstream unproved compiler was substantially faster in this sample. Use the
guarded preview when checking contracts or debugging a failed computation.
Use a separate official proof build before relying on the program.

## Direct command-line comparison

[Linux run](https://github.com/ANRGUSC/rattlec/actions/runs/50757178004/job/156627489608)
· [Raw measurements](../evidence/baseline.json)
· [Reproducer](../tools/baseline.py)

| Same source | Upstream unproved CLI | rattlec preview |
| --- | ---: | ---: |
| Matching output, exit and empty stderr | 27/27 | 27/27 |
| Deliberate panic cases, compilation only | 6/6 | 6/6 |
| Rejected error fixtures | 3/3 | 3/3 |
| Median build on the 27 matching programs | 17.66 ms | 190.34 ms |

One timed build per file per compiler, on a GitHub-hosted x86-64 Linux runner.
Compiler order alternated by input. Timing includes startup and linking and
excludes toolchain installation, standard-library setup and execution.
This compares the native upstream command with `python3 -m rattlec build`.
The latter also starts Python, lowers to Rust, and writes metadata. The first
Rust invocation was an outlier at 6.46 s. Most of the suite uses the Rust
dialect. These timings cannot predict speed for all Rattle programs.
The inputs are the 33 upstream examples and three invalid fixtures in
[the corpus](corpus.md). The unproved jobs run on disposable runners.

## What the guards caught

[Linux run](https://github.com/ANRGUSC/rattlec/actions/runs/50756442974/job/156625100197)
· [Raw measurements](../evidence/comparison.json)
· [Reproducer](../tools/compare.py)

| Test | Upstream unproved | Guarded preview |
| --- | --- | --- |
| Constant return and valid increment | Expected exits 7 and 0 | Same |
| Call with 11 when n must be below 10 | Returns 11 | Precondition trap |
| Function promises 8 and returns 7 | Returns 7 | Postcondition trap |
| Convert 300 to u8 | Returns 44 | Checked cast trap |
| Two live mutable loans | Rejected | Rejected |

This second run uses an instrumentation wrapper around the unproved CLI that
also hashes the compiler and copies the output. Its five-repetition median on
increment was 95.35 ms compared with 143.40 ms for the preview. Use the direct
CLI comparison above for speed decisions.

These are deliberately constructed mistakes. They demonstrate observable
differences but cannot estimate the incidence of bugs in applications.
No memory corruption was observed or tested for.

## Repeat

Prepare the upstream compiler and unproved interfaces as in [proof setup](proof.md).
Run from the project root in an isolated environment.

```sh
python3 -m tools.baseline
python3 -m tools.compare
python3 -m rattlec run examples/increment.rt --unproved
python3 -m rattlec run examples/increment.rt --prove
```

The convenience `--unproved` switch uses the pinned upstream CLI and pays
Python startup costs. It skips the rattlec frontend and guard insertion.
It can be combined with `--prove` to launch a separate proved build.
