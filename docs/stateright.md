# Rattle and Stateright

See [MIR extraction and replay](graph5.md) for the Stateright-TL workflow.

Run the checked [explicit model adapter](../bridge/README.md) to write custom transitions
in Rattle. For the two atomic programs from the design, the compiler can also
derive the finite transition system from the source.

## Check the examples

From the checkout root, with Python 3.11+, Rust 1.90+ and Cargo installed, run

```sh
cargo build --locked --manifest-path model-checker/Cargo.toml
python3 -m tools.check_demos
```

This builds each source as a native preview for type and borrow checking.
It never runs the two endless programs. The extractor processes the same
source bytes through the Rattle eraser, lowers the supported statements to
per-worker instructions, then enumerates all interleavings by breadth-first
search. It writes graphs and replayable reports in `target/demos/`.
The checker tests each reported violation for fairness and formula failure and
replays the lasso a second time from the saved file.

[Observed results](https://github.com/ANRGUSC/rattlec/actions/runs/50757048285/job/156627068808)
use **modulus 4**, at most 10,000 states, Terminal completion, and one fairness
class per worker. Edge counts below precede terminal completion.

| Source and goal | Assumptions | States / edges | Result |
| --- | --- | --- | --- |
| [Spinlock](../examples/starvation.rt), every request by W gets a grant | Weak or strong scheduling | 36 / 60 | [Violated](../evidence/starvation-strong-10000.report.json) |
| Same | Strong scheduling and strong fairness of successful acquisition by W | 36 / 60 | [Verified](../evidence/starvation-strong-acquisition-10000.report.json) |
| [CAS retry](../examples/livelock.rt), A eventually returns | Strong scheduling | 72 / 128 | [Violated](../evidence/livelock-strong-10000.report.json) |
| [Three competing increments](../examples/bounded.rt), A eventually returns | Strong scheduling | 40 / 54 | [Verified](../evidence/bounded-strong-10000.report.json) |
| CAS retry with state limit 2 | Search interrupted | 2 / 1 | Inconclusive |

The waiter in the spinlock cycle takes a failed CAS step while the lock is
held. Both threads run. The waiter misses each opportunity to acquire the
free lock. A cycle that never ran the waiter would violate scheduling fairness.

For the retry loop, A loads zero. B increments the counter. A retries after
a failed CAS. Three more increments by B restore zero modulo four, then A
loads it again. The cycle includes both workers and no successful update by A.

## Extract a different bound

```sh
python3 -m rattlec.extract examples/starvation.rt --names L W --modulus 8 -o target/lock.json
model-checker/target/debug/rattlec-check target/lock.json --response req_W grant_W --fair strong
```

See [checker options](../model-checker/README.md) for exit codes and replay.
To reproduce the direct checks through `stateright/1`, also follow
[the frontend setup](../bridge/README.md), then run `python3 -m bridge.extracted`.
This compares two routes to the same Stateright-TL engine. It does not validate
the extraction against machine code.

## Scope

The extractor handles two workers in one scoped join, static SeqCst AtomicU32
operations, worker-local loads, additions, CAS branches, simple helper calls,
loops and bounded repetitions. A thread step is one shared operation, including
a failed CAS. Both `swap` and `fetch_add` can bind the old value to a local in the
same atomic step. Each worker X has propositions `req_X` at a CAS, `grant_X` on
the step just after CAS success, and `done_X` on return. `acquire_X` labels a
successful CAS. None of these names infer which variable represents a lock.
Use them when the corresponding worker has a single relevant CAS site.

All integer values and additions in the model are reduced modulo N. This
changes the data domain, including the behavior of overflow. The bounded
verdict cannot establish an unbounded property, a Rattle proof, or equivalence
to a program on hardware. An incomplete enumeration has no conclusive verdict.
The extractor rejects unsupported synchronization and executable contracts.
It operates on a restricted source representation, independently of rustc's
textual MIR. The explicit frontend supports richer application-defined state
and executable guards.

## Use the official compiler as the gate

The extractor operates on source. It can run after either native compiler,
without interpreting or executing the generated native program. Prepare
[the unproved interfaces](proof.md), then run

```sh
python3 -m rattlec.extract examples/starvation.rt --names L W --unproved -o target/lock.json
python3 -m tools.compare_extraction
```

The comparison builds each of the three programs twice, then checks the graph
bytes. Identical bytes demonstrate that both compilers accept the input and
that the shared source extractor is independent of the compiler selection.
It is **one extractor**, so agreement does not validate lowering or establish
equivalence between generated binaries. The separate upstream
[`rattle mir` command](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/cli/src/steps.rt)
produces serialized MIR. Supporting that format would require a decoder and
a transition semantics for relevant MIR operations.


## Independent graph checks

[Split increment](../examples/interleavings/split_pair.rt) reads X, then
stores the increment in a separate operation. The other worker increments
twice. With X initially zero and modulus four, one schedule loses both
updates. The first worker reads zero, the second completes both increments,
then the first stores one. Final X can be 1, 2 or 3. The [atomic
variant](../examples/interleavings/ticket_pair.rt) always finishes with X = 3.

The [25 programs](../examples/interleavings/) pair five worker routines
(ticket allocation, split increment, CAS retry, lock acquisition, publication)
with five interference routines (reset, paired increments, conditional claim,
copy, endless churn). These are controlled combinations of ten routines.
Some deliberately never terminate. **Compile only.**

Run the graph checks with Python alone. The unittest suite adds a compile
check for each file when rustc is installed.

```sh
python3 -m tools.check_graphs > /tmp/graph-matrix.csv
diff -u evidence/graph-matrix.csv /tmp/graph-matrix.csv
python3 -m unittest tests.test_graph_matrix tests.test_rmw -v
```

| Modulus | Graphs matched | Reachable states | Directed transitions |
| --- | ---: | ---: | ---: |
| 2 | 25/25 | 326 | 410 |
| 4 | 25/25 | 446 | 586 |
| 8 | 25/25 | 826 | 1,190 |

The [reference model](../tools/check_graphs.py) uses handwritten transition
tables selected by filename. It never consumes the lowered instructions.
Starting at both roots, the checker follows each enabled worker, matching
actions, shared words, proposition sets and destinations. It requires a
one-to-one correspondence between reachable states, including back edges,
independent of internal PC numbering. Any cutoff fails. The [CSV](../evidence/graph-matrix.csv)
reports counts for reproduction. Counts alone cannot pass the comparison.

This checks the finite SeqCst abstraction. It does not compare native
machine behavior, validate source line numbers or model weak memory.
