# Automatic search habit checkpoints

Extraction is frozen; this change only adds an opt-in effectful search lifecycle.
The existing `run-hybrid-search-loop` entry points remain pure with respect to
observation/checkpoint storage. `run-checkpointed-hybrid-search!` loads habit
evidence, delegates to that loop, and saves automatically after selected fronts.

## Loading

Load the ordinary hybrid search modules and, once each, `perspectives`,
`observations`, `aggregates`, `selected_blends`, `retrieval`, `pathmap_storage.py`,
`pathmap_storage.metta`, `checkpoint_session`, and
`hybrid-search-checkpoint-lifecycle.metta`. Retrieve definitions must be loaded
before perspective scoring is compiled. Avoid duplicate imports in PeTTa.
The lifecycle module deliberately performs no eager imports or file writes.

```metta
(run-checkpointed-hybrid-search!
  (HabitCheckpointLifecycle
    "/absolute/path/habits.paths" experiment-1 functional
    &config &observations &aggregates)
  initialization initial-evaluation-context
  refinement-configuration evolution-configuration
  (HabitEvolutionConfiguration 0.99)
  generation-contexts)
```

The wrapper requires fresh habit spaces and a known perspective. It restores an
existing checkpoint, or starts empty if none exists. It replaces the Peircean
evidence field of the initial and generation contexts with a reference to the
same aggregate space and active perspective; alpha and candidate-specific break
evidence are preserved. Initial populations and external evaluation evidence are
still supplied by the caller. This wrapper does not rerun initial sampling.

## Generation boundary

Environmental selection and the non-dominated front calculation are unchanged.
Only after that decision does the loop record the front as perspective-tagged
co-occurrence observations. It rebuilds aggregates and atomically saves both
layers before promoted survivors are evaluated in the next context. Legacy
runtime reinforcement and decay continue as before; decay does not rewrite the
raw observation counts. Empty selected fronts still permit a checkpoint save.

Selection event IDs hash generation plus the complete CandidateId; execution ID
is supplied separately. Retrying the same execution/generation/candidate identity
with the same properties is a duplicate. Changed properties under that identity
are a conflict and fail the lifecycle without overwriting the previous checkpoint.
A new independent execution or later generation is new evidence. Relations are
empty because candidate property sets alone do not prove typed relationships.

Every successful generation and normal completion save automatically. A save
failure propagates rather than silently claiming persistence. If an event is
rejected after other events in a batch, in-memory spaces can contain partial
updates, but the checkpoint remains unchanged; discard those spaces and reload.
Single-writer and local-filesystem checkpoint constraints still apply.

## Restart meaning

Restart restores accumulated habit evidence, not the evolutionary population,
RNG state, refinement state, or generation cursor. Replaying a deterministic
run with stable IDs deduplicates selection events. This is not exact search
continuation. Stable IDs with different selected property content deliberately
fail rather than silently overwrite history. Cross-run execution IDs should be
chosen explicitly.

## Verification

```sh
python3 -B -m unittest habit_memory.tests.test_search_checkpoint_lifecycle -v
```

Tests use real environmental selection and front filtering on controlled
evaluated parents with zero offspring, exercising the real generation update
and checkpoint operations across fresh processes. They cover exclusion of a
dominated parent, next-evaluation habit visibility, restart replay, independent
executions, conflicting replay, public-wrapper empty runs, and generation-context
perspective propagation. This does not validate a full knowledge-extraction-driven
search with external Hom/optimality artifacts or nonzero offspring.

Next: run controlled habit-enabled/disabled search comparisons using fixed seeds
and agreed external evidence, measuring objective changes, selected fronts,
runtime, and memory. Full-population restart/resume is separate scope.
