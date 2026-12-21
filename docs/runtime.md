# Native preview runtime

Plain Rattle and Rust have different thread and lock APIs. The compiler adapts
plain Rattle paths to a small Rust module appended once per crate when needed.
Files in the Rust dialect keep the host APIs, including ordinary
`Result`-returning locks and joins. Their explicit `std::lang::rust::native`
imports select the Rattle adapters.

| Source operation | Preview behavior |
| --- | --- |
| `fn main() -> u8` | A wrapper returns the byte as the process exit code. A nonzero exit can be a successful calculation. |
| `thread::join(first, second)` | A scoped child runs `first`. The caller runs `second`. Both may borrow local data. The pair is returned in argument order. |
| `thread::spawn(work).join()` | A host thread runs the owned closure. Joining returns its result directly. Dropping its handle detaches it. |
| `Mutex::new`, `Mutex::with_level` | Rust mutex with a guard that unlocks on drop or explicit `unlock()`. A poisoned lock traps. Level types are preserved. Ghost levels and lock ordering remain unchecked. |
| Integer and Boolean atomics | Rattle loads acquire and stores release even for `Relaxed`. Read-modify-write uses `AcqRel`. `SeqCst` stays sequentially consistent. Weak CAS uses a strong CAS as in the upstream library. |
| `slot::empty_array`, `from_array`, `take_array` | A tag checks fullness for `get`, `get_mut`, `take`, and `clear`. Only `clear` drops the stored value. The tag changes layout, so code depending on raw slot layout is incompatible. |
| `T: Drop` | An ordinary Rust value can go out of scope. Rattle's linearity obligations still need the proof compiler. |

Other operations use host Rust APIs where available. This includes standard
output, formatting, collections and ordinary Rust allocation. Compatibility is
limited to the tested subset. Imports that rename the entire standard library,
custom synchronization primitives, generic `Atomic<T>`, pointer atomics,
raw layout assumptions, and advanced scoped thread APIs are outside this
subset. A successful preview makes no scheduling, fairness, or termination claim.

## Examples

Run [threads.rt](../examples/threads.rt) to exercise a borrowed mutex, atomic
increments and an owned spawn. The expected output is
`locked=100 atomic=100 combined=200` with exit code 0.

Only **build** [starvation.rt](../examples/starvation.rt) and
[livelock.rt](../examples/livelock.rt). Each contains a deliberately endless
worker. Their `#[total]` attributes are metadata in a preview. The examples
do not establish that a proof compiler accepts those attributes or that a
particular scheduling policy causes starvation or livelock.

The compatibility targets are the pinned Rattle
[thread](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/thread.rt),
[mutex](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/std/src/sync/mutex.rt),
[atomic](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/core/src/sync/atomic.rt)
and [slot](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/core/src/slot.rt)
interfaces.
