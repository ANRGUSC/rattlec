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
