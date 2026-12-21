# Running the official proof compiler

The preview and proof builds produce separate executables. A successful verdict applies only to the executable built by the official compiler from the original Rattle source. The preview can be ready while proof checking continues.

## Prepare a local toolchain

Use a trusted x86-64 Linux host with AVX2, GCC, Git, Rustup, Bash and Bazelisk installed as `bazel`. The [upstream build instructions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md) estimate four to six hours on 12 cores with 32 GiB of memory for bootstrap. Keep the full checkout including AnTT and the x86 model.

```bash
export RATTLE_ROOT="$HOME/rattle-upstream/rattle"
bash tools/bootstrap_oracle.sh
```

With an existing checkout and its bootstrapped compiler, just set `RATTLE_ROOT` to the directory containing `build/rattle`. The `--compiler` option or `RATTLE_BIN` must refer to that same binary, which is the one used by the upstream rules. The runner checks Git HEAD and records the executable's SHA-256. This assumes you trust the checkout, local changes, compiler binary and Bazel cache. Checking HEAD does not authenticate those inputs.

From the rattlec repository, test both a true postcondition and a false one with the real toolchain.

```bash
RATTLEC_LIVE_PROOF=1 python3 -m unittest -v tests.test_proof.LiveProofTest
```

The regular driver tests use fixture executables. They check invocation, error propagation and output handling only.

## Use the two builds

```bash
python3 -m rattlec prove path/to/src/main.rt
python3 -m rattlec build path/to/src/main.rt --prove
python3 -m rattlec run path/to/src/main.rt --prove
```

If there is no `proofs/` directory, the external runner adds the upstream default tactic to a temporary `proofs/Lib.antt` and records `automatic_tactic` in the status. The tactic still has to discharge every obligation. Existing proof directories are copied without modification. Upstream targets use their own proof configuration.

For `src/main.rt` or `src/main.rs`, the proof runner stages unchanged copies of `src/`, `specs/`, `lemmas/` and `proofs/`. Preserve the crate directory name if the AnTT files refer to it by name. A standalone file outside `src/` is copied alone. This path supports a binary with core and std dependencies. Symlinked crate trees and custom project rules are unsupported. Avoid editing the crate until both builds have read their inputs.

The runner uses the [external-module pattern](https://github.com/anthropics/rattle/tree/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/outside) and generates a fresh package with `rattle_binary(proved = True)`. Bazel checks the proof dependencies and produces the final verdict through [Rattle's rules](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/rules.bzl). The module lives in `$XDG_CACHE_HOME/rattlec` (default `~/.cache/rattlec`) to reuse the library cache. The temporary package is removed after the build. For upstream fixtures in `tests/programs` and `tests/first_programs`, `--upstream-target` lets a supported `program_test` use its own declared dependencies.

Set `--proof-timeout` to limit the build in seconds. Give simultaneous proof builds separate directories with `--proof-dir`. Each receives `build.log`, atomically updated `status.json`, and a successful executable named `proved` or `unproved`. Only consume the path in the current status file. The field `source_sha256` covers the entry file and `source_hashes` records all .rt and .rs files in the source tree. Build commands recorded for diagnosis may refer to temporary files.

| Status | Meaning |
| --- | --- |
| `running` | No final verdict. Check the log and the running process. |
| `proved` | The official build succeeded and the executable matched the SHA-256 of the compiler's `NAME.verdict` output. |
| `unproved` | The explicit comparison build succeeded without proof checking. |
| `failed` | The upstream process returned an error. Read the log to distinguish source, proof and tooling failures. |
| `timeout`, `unavailable`, `error` | No usable result. There is no automatic fallback. |

## Optional unproved comparison

The official [command-line interface](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/cli/src/arguments.rt) requires `--unproved` for `rattle build`. Prepare its library artifacts for S2 comparisons with this separate step.

```bash
(cd "$RATTLE_ROOT" && bazel build --output_groups=code //library/{core,os,access,heap,global,alloc,std})
```

The Python API is `run_proof(source, out_dir, *, compiler=None, timeout=None, unproved=False, rattle_root=None, upstream_target=False)` in `rattlec.proof`. It builds without running the artifact. Use a sandbox for differential runs that execute programs, especially unproved builds. Upstream warns that these can corrupt memory even when the source uses only safe constructs.
