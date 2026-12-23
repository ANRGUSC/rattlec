# Building through Rattle MIR

See [MIR extraction and replay](graph5.md) for the Stateright-TL workflow.

Use trusted sources in a disposable Linux x86-64 environment. Follow the
[pinned compiler setup](proof.md) and prepare the library artifacts once.

```sh
(cd "$RATTLE_ROOT" && bazel build --jobs=2 --output_groups=code //library/{core,os,access,heap,global,alloc,std})
python3 -m rattlec.mir --hybrid examples/increment.rt --out-dir target/hybrid-example
python3 -m rattlec.mir "$RATTLE_ROOT/tests/language/named_impls/src/main.rt" --out-dir target/mir-example
target/mir-example/program
```

Each command needs a fresh output directory. It prints the executable path.
The hybrid command tries unchecked native compatibility first. Only a build
rejection recorded in compatibility.json selects upstream MIR. A missing
tool, compiler crash, timeout or program failure cannot trigger a retry.
Inspect hybrid.json for the selected backend and relative artifact path.

The direct MIR command runs three pinned upstream phases. The bodies step
serializes the crate's executable MIR to crate.rtb. The object step consumes
that file and library exports to emit crate.rts. The link step combines it
with prepared library objects using --unproved. The report records step
times and artifact hashes. This format differs from the interpreter's .rtm
and from the textual Rust MIR emitted by the native --mir option.

**Neither mode proves the program.** The upstream MIR path provides no
rattlec runtime guards. It shares the reference compiler's frontend and
backend. Output agreement measures practical execution compatibility and
cannot independently validate those components. These commands do not
extract a Stateright state graph. The default guarded CLI remains unchanged.

## Reproduction

Run `python3 -m tools.mir_inventory` from the checkout root. It executes
trusted code with host privileges. The frozen 463 paths each get one candidate
build and a separate reference build. Selection is complete before the
reference runs. Both programs receive empty stdin and separate fresh working
directories. A match requires equal exit status, equal stdout digest and
empty stderr without signals or timeouts. All failures stay in the denominator.
The gate requires 440 matches. Inspect target/mir-inventory.json for individual
observations and separate counts by backend. Thread scheduling and host
resource limits can change the result between runs.

## Results

Both runs used upstream revision `3237c1496bb7566637d2bacf51c67d8c984d4e56`
and the [same frozen paths](inventory-7304518.tsv). The 95% gate requires
440 matches. Both runs passed.

| GitHub Actions run | Native matches | Upstream MIR matches | Combined |
| --- | ---: | ---: | ---: |
| [b85ec76](https://github.com/ANRGUSC/rattlec/actions/runs/51027226630) | 404 | 53 | 457/463 (98.70%) |
| [ef6c9d2](https://github.com/ANRGUSC/rattlec/actions/runs/51027646689) | 403 | 52 | 455/463 (98.27%) |

At ef6c9d2 all 52 programs routed through MIR matched. Each produced a
serialized body, object and linked executable. The eight misses all occurred
on the native path. A failure after accepting a program remains visible.

| Outcome | Programs |
| --- | --- |
| Compiler error | `dialect/async_blocks`, `programs/cancel`, `programs/migrating` |
| Signal or stderr | `collections/kept`, `dialect/tree_model` |
| Different output | `system/no_descriptors` (resolver error), `programs/printers` (print order) |
| Compile timeout | `arrays/large` |

The earlier run matched `printers` and reached MIR for `arrays/large`.
The separate [native inventory](campaign2.md#hosted-results) also matched
`printers`. Adding its 404 to the 52 from another run would overstate the
observed total. To compare future changes, inspect per-path outcomes in
`mir-inventory.json` and rerun timing-sensitive cases separately. Keep the
original run intact.
