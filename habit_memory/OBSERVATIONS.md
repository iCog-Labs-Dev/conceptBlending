# Habit observations

Load `perspectives.metta` and `observations.metta` into the caller, and load
`perspective_config.metta` into a separate configuration space:

```metta
!(import! &self perspectives)
!(import! &self observations)
!(bind! &config (new-space))
!(import! &config perspective_config)
!(bind! &observations (new-space))

!(store-habit-observation! &observations &config
    observation-1042 functional wikipedia-sentence-9182
    (knife cutting) ((knife UsedFor cutting)))
!(get-habit-observation &observations observation-1042)
```

The write returns `(Stored observation-1042)` and stores these flat facts:

```metta
(HabitObservation observation-1042)
(ObservationPerspective observation-1042 functional)
(ObservationSource observation-1042 wikipedia-sentence-9182)
(ObservedConcept observation-1042 knife)
(ObservedConcept observation-1042 cutting)
(ObservedRelation observation-1042 knife UsedFor cutting)
```

## Validation

IDs, source references, perspectives, concepts, and relation names must be
ground symbolic atoms. Use namespaced IDs such as `observation-1042`, not
numeric IDs or executable function names. At least one concept is required;
relations may be empty. Every relation is a triple `(left relation right)`;
both endpoints must be observed concepts, and its configured perspectives must
include the observation's perspective. Unknown or mismatched relations are
rejected. Canonical concept resolution belongs to the upcoming ingestion stage.

Validation returns `Valid` or `(Invalid Identity|Perspective|Concepts|Relations)`.
Invalid input is checked before storage and writes no facts. Concepts and
relation triples are deduplicated within each accepted observation. Direction
is preserved for relation triples.

## Duplicate identity

A source reference identifies one sentence, structured assertion, or blend
execution. Emit all evidence for that source and perspective in one call.

- Same observation ID and same content: `(Duplicate existing-id)`.
- Same source and perspective with the same content, even under a new ID:
  `(Duplicate existing-id)`.
- Reusing an ID with changed content: `(Conflict ObservationId existing-id)`.
- Reusing a source and perspective with changed content:
  `(Conflict SourcePerspective existing-id)`.
- Independent source units can contain identical associations and are stored
  separately. Different perspectives for the same source are also separate.

Content equality ignores list order and repeated concepts/relations. Conflicts
leave existing evidence intact; revision/replacement is not implemented here.
Generate stable source-unit references so repeated imports can be recognized.

## Storage boundary

The module accepts a caller-owned space and uses standard `match` and
`add-atom` operations over the flat schema. It introduces no SQLite dependency
or file format, leaving a boundary for a PathMap-backed space/adapter. This step
is tested with PeTTa `new-space`, not a persistent PathMap backend.

Writes assume a valid store maintained through this API and a single writer.
Concurrent atomic insertion, durable commits, and recovery must be supplied by
the eventual backend. Existing `memory.metta` persistence is unchanged. Aggregate
counts, corpus ingestion, and sampling/scoring integration are later steps.

Run validation from `PeTTa/`:

```sh
sh run.sh ../habit_memory/tests/observations_tests.metta
sh run.sh ../habit_memory/tests/perspectives_tests.metta
```
