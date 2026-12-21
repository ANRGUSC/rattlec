# Compatibility campaign 2

The [previous campaign](inventory.md) left 293 of the original 463 eligible
standalone upstream programs matching (63.28%). Campaign 2 targets at least
440 of the **same 463 paths** (95.03%) at upstream revision
`3237c1496bb7566637d2bacf51c67d8c984d4e56`.

Workstreams:

- Language syntax and lowering, including proof-only syntax, cast and numeric
  support and Rust dialect differences.
- Preview runtime and standard library compatibility, with behavioral tests.
- Compiler/toolchain and measurement infrastructure, including repeatability
  and explicit opt-in modes.

Acceptance: compare exit code and stdout, with no runtime stderr, against the
pinned official unproved compiler. Preserve the original denominator and
report missing, lost, gained and mismatching programs. Track the default
guarded compiler and any explicit compatibility mode independently; neither
proof erasure nor enabling unchecked operations demonstrates proof validity.
Do not count upstream compiler fallback as a match from the preview compiler.
Run the regular regression suite and the paired upstream inventory on the
combined branch. Do not declare success from a compilation-only screen.

The target concerns this particular corpus, not a percentage of the language
specification or proof soundness. Nondeterministic programs and environment-sensitive
differences need separate evidence rather than changes to the denominator.

The Linux descriptor and socket adapters are an experimental x86-64 Linux
subset, available only when the caller explicitly enables trusted unsafe code.
They validate slice lengths and return host errno values. They do not enforce
Rattle's I/O log or descriptor ownership specifications. Unsupported operations
are not simulated. Raw descriptors can have normal process side effects.

## Implemented in the campaign branch

- Proof-only and dialect annotations, level parameters, macro syntax, and
  a subset of named-implementation and thread-local constructs. The latter
  require the explicit compatibility mode.
- Native files, directory iteration, positional vectored I/O, collection and
  fallible allocation helpers, and promise/thread synchronization.
- Rust edition selection and experimental syntax in explicit compatibility
  mode. The guarded and unchecked artifacts and reports are separate.
- Slice copy operations including the distinction between `Copy` and `Clone`;
  raw memory intrinsics remain unsafe and require explicit opt-in.

The intermediate local replay of 463 historical official outputs recovered
338 exact guarded matches (73.00%) and 378 exact unchecked matches (81.64%).
Further changes followed that replay. This is not a fresh paired hosted
measurement or evidence of the 95% acceptance target. See the integration
branch's Upstream inventory workflow artifact for the current paired result.

Open gaps include named witness selection, dynamic and async trait methods,
Rattle-specific pinning and layouts, allocator-reuse guarantees, exact
rounded floating point, and non-standard collection behavior. Host resolver
errors and scheduler-dependent output may also differ. A future effort should
prioritize supporting these semantics rather than suppressing diagnostics or
changing the frozen corpus.

A subsequent full local replay before the final shared-file fix measured
346/463 guarded (74.73%) and 401/463 opt-in (86.61%). It identified a
regression in `shared_files`: the wrapper lacked `Read` for shared `&File`.
The regression was fixed by forwarding shared-reference Read, Write and Seek
to the underlying host file. Both modes then matched the historical fixture
exactly. The late pinned-value change also recovered `pins/function_values`
in opt-in mode. Re-run the full paired measurement on the new commit before
publishing any final percentage.

The 95% target remains open. A promising way to avoid duplicating all of
Rattle's type and layout rules is to investigate the pinned compiler's
[`mir` and `interpret` phases](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/cli/src/arguments.rt),
which expose MIR and an interpreter separately from proof checking. A typed
MIR-based backend for supported guard instrumentation and state extraction
would be a separate, clearly identified mode; using upstream unproved builds
as a fallback would not count toward the independent preview goal.
