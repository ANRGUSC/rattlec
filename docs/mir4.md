# Inspecting executable Rattle MIR

See [MIR extraction and replay](graph5.md) for the Stateright-TL workflow.

Use the [pinned Linux compiler and library setup](mir.md) with trusted
single-file crates. To build a fresh snapshot and inspect it, run

```sh
python3 -m rattlec.analyze examples/increment.rt --out-dir target/inspect
python3 -m rattlec.mir_analysis target/inspect/crate.rtb -o target/bodies.json
```

The first command runs the upstream `bodies` stage and retains the input,
`crate.rtb`, `cfg.json` and `contracts.json`. The second command works
offline on the binary alone. It emits just the artifact analysis and refuses
to replace an existing output. Omit `-o` for stdout.

## What survives lowering

The [example](../examples/increment.rt) gives `increment` a precondition
`n < 255` and a postcondition `result ≡ n + 1`. In the pinned artifact
`rattle_preview::increment` takes and returns an unsigned byte. Its two
nodes assign a strict addition of local 0 and the constant 1 to local 1,
then return local 1. The call in `main` names the same item ID.
There is no executable check of either clause in these nodes. Strict
addition still has its own arithmetic semantics.

The packed function format carries no contract predicates, argument names,
or statement source spans. Original source clauses and source lines come
from the separate scanner in `contracts.json`. The source and artifact digests
let consumers detect stale inputs. Candidate function IDs in `cfg.json` are
name matches for navigation. Macros, generated functions, and methods can
leave ambiguous or missing matches. Neither a match nor a digest proves
that a clause is enforced. The analysis writes no guards into MIR and
returns no proof verdict.

## Reading schema 1

* `functions` and `linked` contain item IDs, names, generics, parameter
  types, a result type, variable types, an entry index, and nodes. A
  header with no implementation has `has_body=false` and null entry.
  `declarations` includes types, impl witnesses, statics and their initial
  values. `roots` records exported or otherwise required IDs, not a list of
  executable starting points.
* An item ID is a 16-digit lowercase hex string. A packed enum has a
  `kind` and ordered `args`. Structs have named fields. The
  [wire table](../rattlec/mir_schema.py) gives field order and types.
  Keep integers at full precision, including 128-bit switch keys.
* A node ID indexes its function's `nodes`. `offset` counts bytes from
  the start of the artifact. A direct call has a `callee` item ID. Method
  and indirect calls retain their operands with null `callee`. External
  callees need not have bodies or names in this crate.
* `successors` describes normal intraprocedural control flow. A call
  points to the continuation if it returns. Conditional edges are ordered
  true then false. A switch lists key sets in `args[1]`, with one successor
  per set in first-match order and a final default. Repeated targets are
  intentional.
* Only blocks and loops count toward an exit's depth. Exiting a block
  continues after it. Loop fallthrough and exits targeting a loop return
  to its header. A synthetic `Resume` at offset -1 lists possible coroutine
  labels and destinations. An unmatched tag aborts. A synthetic
  `MissingReturn` with null offset denotes falling off the function.
  The graph preserves unreachable statements. It does not simulate
  memory, implicit faults, resource bounds or interprocedural behavior.

## Format and checks

The decoder targets upstream revision
`3237c1496bb7566637d2bacf51c67d8c984d4e56` and requires the bootstrap
source hash `178810e5606b0129`. The relevant upstream files are
`compiler/cli/src/exports.rt`, `compiler/backend/bodies/src/bodies.rt`,
`compiler/encoding/src/checksum.rt` and `compiler/mir/src/{pack,raw,derive}.rt`.
Control flow follows `compiler/interpreter/src/denotation/frame.rt`.
This input format differs from an interpreter file or a native Rust MIR dump.

The reader checks format tags, lengths, version and limits checksums,
the bodies checksum, the footer and packed item boundaries. It parses
optimizer summaries separately to avoid counting their calls twice.
Optional export lookup pages play no role in analysis. Checksums detect
damage but do not authenticate the producer. This reader does not
type-check arbitrary binaries or validate dependency versions, and deeply
nested inputs can exceed the Python recursion limit.

Run the wire tests anywhere with Python 3.11 or newer. With the pinned
toolchain available, add the live compiler tests.

```sh
python3 -m unittest tests.test_mir4
python3 -m tools.analysis_samples
RATTLEC_MIR_SAMPLES=target/analysis python3 -m unittest tests.test_mir4
```
