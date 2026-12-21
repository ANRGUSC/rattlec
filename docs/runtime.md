# Native preview runtime

Plain Rattle and Rust have different thread and lock APIs. The compiler adapts
plain Rattle paths to a small Rust module appended once per crate when needed.
Files in the Rust dialect keep the host APIs, including ordinary
`Result`-returning locks and joins. Their explicit `std::lang::rust::native`
imports select the Rattle adapters. Both dialects can also use the descriptor
helpers under `std::io`.

| Source operation | Preview behavior |
| --- | --- |
| `fn main() -> u8` | A wrapper returns the byte as the process exit code. A nonzero exit can be a successful calculation. |
| `thread::join(first, second)` | A scoped child runs `first`. The caller runs `second`. Both may borrow local data. The pair is returned in argument order. |
| `thread::spawn(work).join()` | A host thread runs the owned closure. Joining returns its result directly. Dropping its handle detaches it. |
| `Mutex::new`, `Mutex::with_level` | Rust mutex with a guard that unlocks on drop or explicit `unlock()`. A poisoned lock traps. Level types are preserved. Ghost levels and lock ordering remain unchecked. |
| `thread::scope`, `spawn`, `spawn_with_stack` | Scoped closures may borrow locals. The host scope joins dropped handles. A scoped handle exposes `is_finished()` and returns a value directly from `join()`. Use inferred scope types, since Rust needs two lifetimes. |
| `thread::spawn_endless` | Detaches a worker. The preview cannot check the proof's liveness obligations. |
| `Condvar`, `Listener` | `wait` releases and reacquires the mutex. `listen` records the notification generation before unlocking. Both use one wait set. Always recheck the predicate after wakeup. |
| `RwLock`, `RwLock::with_level` | Direct read and write guards, direct `get_mut` and `into_inner`. Unleveled locks also support `try_read` and `try_write`. Contention returns `TryLockError::WouldBlock`. Poisoning traps. |
| Integer and Boolean atomics | Rattle loads acquire and stores release even for `Relaxed`. Read-modify-write uses `AcqRel`. `SeqCst` stays sequentially consistent. Weak CAS uses a strong CAS as in the upstream library. |
| `slot::empty_array`, `from_array`, `take_array` | A tag checks fullness for `get`, `get_mut`, `take`, and `clear`. Only `clear` drops the stored value. The tag changes layout, so code depending on raw slot layout is incompatible. |
| `T: Drop` | An ordinary Rust value can go out of scope. Rattle's linearity obligations still need the proof compiler. |

Other operations use host Rust APIs where available. This includes standard
output, formatting, collections and ordinary Rust allocation. Compatibility is
limited to the tested subset. Imports that rename the entire standard library,
custom synchronization primitives, generic `Atomic<T>`, pointer atomics,
raw layout assumptions, and deferred work, explicitly typed single-lifetime scopes are outside this
subset. A successful preview makes no scheduling, fairness, or termination claim.

## Native names, bytes and exit status

- `std::lang::rust::native` exposes Rust comparison, hash and borrowing
  traits, maps, sets, heaps and entry types alongside the Rattle lock and
  thread adapters. The preview relies on the host's ordinary trait laws.
  Custom loose equivalence, collection conversions and proof of ordering
  laws are outside the adapter. The `Unconditional` marker is proof-only.
- Plain Rattle file-level imports provide `abort`, Unix `OsStr` byte
  access and `destroy_empty` for vectors, lists, deques, hash maps and
  ordered maps. The preview traps on a nonempty collection. This checks
  the operation's precondition without enforcing linear ownership.
- Plain Rattle `ExitCode` has `to_u8()` and `Termination::report` for codes,
  unit and results. The host termination trait passes that byte to Linux.
- The host streams support `io::read`, `write`, vectored reads and writes,
  `write_all`, and standard input and output sessions. Reads use descriptor
  0. Writes use 1 or 2. Other descriptors return EBADF. Vectored operations
  consider up to 1024 buffers. Rust buffering can change partial transfer
  sizes, interleavings, and the number and timing of system calls. Do not use
  these adapters to validate syscall traces or reason about raw descriptors.
- Linux `env::args().next_bytes()` and `env::var_bytes` retain non-UTF-8
  bytes. Arguments and environment are each snapshotted on first use.
  `try_args` validates UTF-8 before returning the iterator.

[Unmodified upstream regression cases](../fixtures/upstream/runtime/) run
through the CLI in `python3 -m unittest tests.test_upstream_runtime -v`.
These include multi-buffer binary copying, an invalid descriptor, empty
inputs, the reader/writer and listener examples, and custom job ordering.

## Examples

Run [threads.rt](../examples/threads.rt) to exercise a borrowed mutex, atomic
increments and an owned spawn. The expected output is
`locked=100 atomic=100 combined=200` with exit code 0.

Run `python3 -m rattlec run examples/bounded_queue.rt` for a
[bounded FIFO channel](../examples/bounded_queue.rt). Four producers share
three slots with three consumers. The run checks exactly-once delivery of
256 distinct messages and drains the buffer on close. This is a native
preview example, outside the atomic extractor. The pinned plain Rattle
library has no `std::sync::mpsc` module. Rust-dialect channels use host Rust.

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
