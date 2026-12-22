# Runnable Objective 3 component flow

From the repository root:

```sh
sh PeTTa/run.sh habit_memory/objective3_demo.metta
```

Or from PeTTa:

```sh
sh run.sh ../habit_memory/objective3_demo.metta
```

The demo uses a separate `habit_memory/.cache/objective3-demo.paths` checkpoint.
Override it with `HABIT_CHECKPOINT=/absolute/path/demo.paths`. Reuse the default
execution ID to demonstrate duplicates; set `HABIT_EXECUTION=experiment-2` for
independent selected-blend evidence. The PathMap snapshot binary must be built
first; see PATHMAP.md. It does not touch legacy memory.metta.

## Terminal stages

1. Load the checkpoint or start empty; print the checkpoint path and status.
2. Extract the frozen local Wikipedia sample. Print import statuses, normalized
   observations, typed relations, article URLs, and sentence texts.
3. Rebuild and display perspective-specific aggregate facts.
4. Use real habit strengths and the shared hybrid sampling functions to build
   a target, print the five Gaussian subproblems, and draw ten vectors per group
   with seed 19. Print the explicit source degrees and property mappings.
5. Project coordinates onto the declared source pairs at threshold 0.5. Score
   every projected property set with the existing habit bonus, breaking, and
   Peircean quality functions. Log all 50 vectors, property sets, and scores.
6. Choose the highest scalar Peircean quality; ties keep the earliest candidate.
7. Record that winner as a perspective-tagged co-occurrence observation and
   rebuild aggregates. No typed relation is invented for the selected blend.
8. Save both layers to PathMap and report completion. Rejected updates do not save.

The mapping pairs are camping_knife/camping and knife/cutting. Some draws produce
empty property sets, whose score is zero. The source vocabulary is an explicit
small Concept AtomSpace; extraction does not download live Wikipedia.

## Scope

This runs the implemented Objective 3 components together. It is not the full
quantale pipeline: source degrees and generic mappings are controlled demo inputs,
not LLM/GNN extraction or colimit construction. Pair emergence and synergy are
explicit constants of 0.5 for illustration, not measured emergence. Alpha is 0.6,
kappa is 0.5, and the active perspective is functional. Selection maximizes this
one score; it is not a multi-objective Pareto search or the iterative search loop.
Sampling values are genuine seeded draws. Habit counts come from observations,
not static count assignments. Changing settings under a reused execution ID can
produce an intentional observation conflict; use a new ID for a new experiment.

On first run, the two corpus units are stored. On replay they are duplicates.
The selected winner is also a duplicate on an unchanged repeated execution.
Independent runs reinforce its co-occurrence while preserving source histories.

Tests invoke this actual entry point in fresh processes, including execution
from PeTTa/, restart replay, 50 candidate logs, and independent-run reinforcement:

```sh
python3 -B -m unittest habit_memory.tests.test_objective3_demo -v
```
