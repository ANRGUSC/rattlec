# Building through Rattle MIR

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
