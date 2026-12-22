# PathMap habit checkpoints

The custom KB source under
`a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb`
was brought from `origin/quantale-pipeline-optimization-expansion`. Its existing
property/algebra index remains unchanged. The new `habit-snapshot` binary stores
observation and aggregate facts in a separate PathMap checkpoint, using the same
portable path serializer as that KB. It does not require MORK or SQLite.

The verified dependency is https://github.com/Adam-Vandervorst/PathMap.git,
release_0.3.0, pinned to `8b8802a54cef1426f0f43158331900205713be98`.
The original manifest required an untracked sibling checkout; the Git pin makes
that dependency reproducible. Cargo.lock includes the corresponding derive crate.

## Build

With Cargo on PATH, from the repository root:

```sh
cargo build --locked --manifest-path a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb/Cargo.toml --bin habit-snapshot
```

For this session Rust is installed in `/tmp/habit-cargo` and `/tmp/habit-rustup`:

```sh
CARGO_HOME=/tmp/habit-cargo RUSTUP_HOME=/tmp/habit-rustup /tmp/habit-cargo/bin/cargo build --locked --manifest-path a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb/Cargo.toml --bin habit-snapshot
```

These temporary toolchain directories may be removed by the OS; a permanent
Rust installation can use the same pinned manifest. Generated binaries are ignored.

## PeTTa use

### Runnable entry point

From the repository root, after building the snapshot binary:

```sh
sh PeTTa/run.sh habit_memory/checkpoint_main.metta
```

This separate entry point leaves the original `main.metta` demo unchanged. It
creates fresh runtime spaces, loads an existing checkpoint or starts empty,
records the explicitly configured selected event, refreshes aggregates, and
saves only after an accepted `Stored` or `Duplicate` result. Its output reports
startup, update, and save status. Corrupt/unreadable checkpoints fail rather
than being silently replaced.

The default checkpoint is `habit_memory/.cache/habits.paths`. Override it and
the execution identity with:

```sh
HABIT_CHECKPOINT=/tmp/my-habits.paths HABIT_EXECUTION=experiment-1 sh PeTTa/run.sh habit_memory/checkpoint_main.metta
```

The example event is `(knife cutting)` under `functional`, with `UsedFor`.
Edit the `selected-*` definitions to change it. A stable execution/selection ID
is a replay; changing the execution ID represents independent evidence. Do not
generate a new execution ID when retrying an interrupted execution.

The reusable `run-habit-checkpoint-session!` in `checkpoint_session.metta`
accepts a path, fresh observation/aggregate spaces, configuration, execution ID,
selection ID, perspective, properties, and relations. Invalid/conflicting
updates return `CheckpointNotSaved`. This entry point records an already-selected
event; it does not run hybrid search or select a winner.

```sh
python3 -B -m unittest habit_memory.tests.test_checkpoint_entry -v
```

Load the existing observation/aggregate modules and these two bridge modules
once (use paths relative to your main script):

```metta
!(import! &self "pathmap_storage.py")
!(import! &self pathmap_storage)
!(save-habit-pathmap! "/absolute/path/habits.paths" &observations &aggregates)
```

After starting another process and creating fresh spaces:

```metta
!(load-habit-pathmap! "/absolute/path/habits.paths" &observations &aggregates)
```

Load returns `PathMapCheckpointLoaded`; it rejects nonempty habit spaces with
`(PathMapRestoreRejected NonemptySpaces)` rather than merging or inflating counts.
Both layers may share one space. Unrelated facts are not checkpointed. Call the
existing selected-blend update operation after loading; its source identity rules
still govern replay, conflict, and independent evidence. Refresh aggregates before
saving if observations were modified directly. Saving does not recompute them.

By default the Python bridge invokes `target/debug/habit-snapshot`; set
`HABIT_PATHMAP_BINARY` to override the executable, e.g. for a release build.

## Persistence contract

PathMap keys contain an observation/aggregate tag and each canonical MeTTa fact.
The format starts with `habit-pathmap/1`. One checkpoint contains both layers.
The writer flushes and syncs a sibling temporary file, atomically renames it,
then syncs the containing directory. This requires a local filesystem supporting
those operations and a single writer; concurrent writers are unsupported.

This is explicit checkpoint persistence, not a transparent PathMap-backed
`match` implementation. Queries run against restored PeTTa spaces. Backend-native
typed habit queries, incremental shard updates, automatic search-loop commits,
and migration of legacy memory files are not implemented. No typed-relation or
perspective information is discarded by the checkpoint format.

## Tests

```sh
python3 -B -m unittest habit_memory.tests.test_pathmap_persistence -v
cargo test --locked --manifest-path a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb/Cargo.toml
```

The restart test launches three separate SWI-Prolog/PeTTa processes. It verifies
initial save, restored counts and relations, duplicate replay, conflict rejection,
new execution reinforcement, perspective isolation, second save/reload, and
nonempty-space rejection. Additional tests cover empty checkpoints, unexpected
fact rejection without overwriting a valid checkpoint, and corrupt headers.
