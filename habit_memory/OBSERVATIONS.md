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
counts are described below; corpus ingestion and sampling/scoring integration
are later steps.

Run validation from `PeTTa/`:

```sh
sh run.sh ../habit_memory/tests/observations_tests.metta
sh run.sh ../habit_memory/tests/perspectives_tests.metta
```

## Import Concept AtomSpace assertions

Also import `concept_import.metta`, then supply separate vocabulary and
assertion spaces (or the same space for both):

```metta
!(import! &self concept_import)
!(import-concept-atomspace! &observations &config &concepts &assertions concept-kb-v1)
```

The importer visits only relation names in the configuration, deduplicates
identical assertions, and emits one observation per configured perspective.
Return values report `Stored`, `Duplicate`, or `Skipped` for each assertion.
`import-habit-assertion!` additionally supports importing one supplied assertion:

```metta
!(import-habit-assertion! &observations &config &concepts concept-kb-v1
    UsedFor knife cutting)
```

The vocabulary recognizes symbolic endpoints of binary facts and explicit
`(Concept name)` / `(Property name)` declarations. Directed `FormOf` and
`Synonym` edges resolve an alias to a preferred target, recursively. Multiple
distinct targets, cycles, or unknown endpoints are flagged without writing
observations. This is a conservative directed-alias policy, not a general
equivalence-class resolver; a symmetric synonym graph needs a preferred-target
normalization policy before import. Concept/property atoms retain their names;
this step does not add a role-classification schema.

Stable source IDs join dataset namespace, original relation, and original
endpoints using `|`; observation IDs also include the perspective. Input symbols
containing `|` are rejected to avoid key collisions. Keep the dataset namespace
stable across reimports. Distinct original assertions retain separate provenance
even when canonicalization gives them the same endpoints. Metadata weights are
ignored: an assertion is one bootstrap evidence unit, not a corpus frequency.
Lexical edges guide canonicalization but are not observations unless explicitly
mapped in configuration. Relation names are matched exactly; source-specific
spellings such as `hasproperty` need an explicit mapping or upstream normalization.

This step imports already-loaded spaces; it neither downloads a corpus nor
connects persistent PathMap storage. The full evidence dataset is absent in
this checkout; tests cover the checked-in extraction fixture and synthetic cases.

```sh
sh run.sh ../habit_memory/tests/concept_import_tests.metta
```

## Perspective-specific aggregates

Import `aggregates.metta` to calculate the second storage layer:

```metta
!(import! &self aggregates)
!(bind! &aggregates (new-space))
!(build-habit-aggregates &observations)
!(rebuild-habit-aggregates! &observations &aggregates)
```

`build-habit-aggregates` returns a pure `(HabitAggregates (facts...))` snapshot.
`rebuild-habit-aggregates!` replaces the four aggregate fact types in the target
space and returns `(AggregatesRebuilt number-of-facts)`. That number is the
number of materialized statistics, not the number of observations.

```metta
(PerspectiveObservationCount functional 2)
(PerspectiveConceptCount functional knife 2)
(PerspectivePairCount functional cutting knife 2)
(PerspectiveRelationCount functional knife UsedFor cutting 2)
```

Every completed observation contributes once to its perspective's total, once
per distinct concept, once per distinct unordered concept pair, and once per
distinct directed relation triple. Pair endpoints are sorted with `sort-atom`;
only distinct concepts form a pair. A self-relation is still retained as a typed
relation count. Multiple relations in one observation do not multiply that
observation's pair count. Singleton observations contribute totals and marginal
concept counts but no pairs. No cross-perspective merging or fallback occurs.

The source must contain validated observations maintained through the storage
API. Only records with a `HabitObservation` marker participate. Aggregation is
not a repair/validation mechanism for externally corrupted stores. Observation
facts and unrelated target facts are preserved, including when source and target
are the same space. Rebuilds remove stale aggregate entries and never accumulate
old counts. New observations require an explicit rebuild to refresh statistics.

This implementation is a deterministic full rebuild for initial validation,
using in-memory key lists and repeated tallying. It is not a streaming or
incremental large-corpus index. It adds no SQLite dependency; PathMap durability,
atomic publication, and optimized aggregation remain backend work. Rebuilds
assume a single writer and are not transactionally published to concurrent readers.
The retrieval operations are described below; scoring integration remains a
separate step.

```sh
sh run.sh ../habit_memory/tests/aggregates_tests.metta
```

## Retrieval from aggregates

Import `habit_memory.metta` for the existing formulas/weights and
`retrieval.metta` for these read-only operations. Pass the aggregate space, not
the legacy `(habit-memory history)` value:

```metta
!(import! &self habit_memory)
!(import! &self retrieval)
!(get-habit-count &aggregates functional knife cutting)
!(get-habit-relations &aggregates functional knife cutting)
!(get-habit-strength &aggregates functional knife cutting)
!(get-habit-neighbors &aggregates functional knife 10)
```

- Count returns an observation count, or `0`. Pair order does not matter;
  a self-pair returns the concept's marginal count.
- Relations return directed `(relation count)` entries sorted by relation name,
  or `()`. Reversing endpoints queries the opposite direction.
- Strength uses the existing Jaccard and normalized positive PMI formulas. With
  the current shared weights, it is `(0.4 * J + 0.3 * normalized-PMI) / 0.7`.
  All marginals and totals come from the same effective perspective. No evidence
  yields `0.0`; no embeddings or model downloads are invoked by this interface.
  The legacy three-argument strength function remains available unchanged.
- Neighbors return `(Neighbor concept strength)` entries, descending by strength
  and alphabetically for ties. Supply an integer limit; zero/negative limits
  return `()`, and a large limit returns all observed neighbors. Self-neighbors
  are excluded. Unobserved pairs are not enumerated as neighbors.

For pair queries, positive exact-perspective pair evidence takes precedence.
Otherwise only `general` is consulted. A relationless exact pair returns no
typed relations, even if general has relations. Counts from different
perspectives are never merged, and `general` never falls back to another
perspective. Unknown perspective names behave like a perspective with no
evidence; vocabulary validation belongs at the calling boundary.

Neighbors use the exact perspective when it has any observed neighbors for the
concept; otherwise they use only general. They do not fill spare slots from
general or merge perspective lists. Scores use the same selected perspective.

The four functions assume a valid rebuilt aggregate store with one count fact
per key and grounded symbolic query arguments. Reads use keyed `match` patterns
and do not scan source observations. Neighbor candidates are fetched in both
pair directions and ranked locally; backend-native top-k and persistent PathMap
execution have not yet been implemented or benchmarked.

```sh
sh run.sh ../habit_memory/tests/retrieval_tests.metta
```

## Sampling handoff

Hybrid search now offers a seven-argument `initialize-habit-biased-populations`
entry point with the aggregate space as its final argument. It passes the active
perspective into mapped-property habit lookups before constructing the existing
Gaussian sampling target. See the hybrid-search README's perspective-aware
sampling section. The six-argument legacy initializer and the standalone demo
retain their previous behavior. Perspective-aware scoring and explicit
perspective-tagged observation updates are described below.

## Perspective-aware Peircean scoring

Load `habit_memory.metta`, `retrieval.metta`, and `peircean_scoring.metta` once
each. Add the perspective immediately after the aggregate-space argument:

```metta
(habit-bonus &aggregates functional (knife cutting))
(habit-break &aggregates functional ((knife cutting 0.7)))
(score-peircean-quality &aggregates functional
    (knife cutting) ((knife cutting 0.7)) 0.6 0.5)
```

The same extra argument is supported by `habit-weighted-joint-from-memory`,
`habit-weighted-weakness`, `sum-habit-strength-to-rest`, `habit-bonus-from-list`,
`weighted-habit-bonus-pairs`, `habit-break-pair`, `evaluate-habit-candidate`,
and `evaluate-peircean-candidate`. Legacy arities are unchanged.

Every pair lookup uses perspective-aware retrieval, including general-only
fallback and shared Jaccard/normalized positive-PMI weights. Formulas are
unchanged: bonus sums pair strengths; breaking sums
`(1 - strength) * pair-emergence`; quality is
`alpha * bonus + (1 - alpha) * breaking * synergy`. Missing pairs have strength
zero, hence contribute their supplied pair-emergence to breaking. Empty lists
contribute zero. Candidate properties should represent sets, as before; score
normalization and deduplication semantics have not changed.

In a hybrid evaluation context, use this record instead of precomputed strengths:

```metta
(PerspectivePeirceanEvaluationEvidence
  0.6
  (HabitAtomspace &aggregates)
  (Perspective functional)
  (HabitBreakEvidence
    ((CandidateHabitBreakPairs 0 0 ((knife cutting 0.7))))))
```

`hs-evaluate-peircean` reads current aggregates for all candidate and break pairs
and records the requested perspective in its result. An absent candidate break
entry remains `Blocked`; an explicit empty pair list means zero breaking and
can be evaluated. Pair-emergence evidence and synergy remain caller-supplied.
Use the same active perspective as sampling; labels such as `functional` and
`functional_use` are not implicitly translated.

Context refresh preserves this record and its space reference. Legacy memory
reinforcement/decay does not modify aggregate-backed evidence. The explicit
selected-blend operations below record observations and rebuild aggregates.
Scoring is read-only and uses no SQLite-specific operations;
persistent PathMap integration remains separate backend work.

Run from the repository root:

```sh
sh PeTTa/run.sh habit_memory/tests/perspective_scoring_tests.metta
sh PeTTa/run.sh habit_memory/tests/perspective_scoring_refresh_tests.metta
```

## Record selected blends and refresh aggregates

Load `perspectives.metta`, `observations.metta`, `aggregates.metta`, and
`selected_blends.metta` once each. Call only after selecting a blend:

```metta
(record-selected-blend! &observations &aggregates &config
  execution-2026-01 generation-1-winner functional
  (knife cutting) ((knife UsedFor cutting)))
```

Returns `(SelectedBlendUpdate observation-status refresh-status)`. Execution and
selection IDs are caller-assigned symbolic source-unit IDs. Keep them stable on
retries. Use a new execution ID for an independent run; include generation in
selection IDs if each generation represents a separate event. IDs and
perspective labels cannot contain the reserved separator `|`.

The source is `blend|execution|selection`; the observation ID also includes its
perspective. Repeating an event returns `Duplicate` without increasing counts.
Changed content under the same identity returns `Conflict`. Independent events
with identical property sets each count once. Distinct perspectives for one
event are separate observations. Optional relations must match the perspective;
no relation is invented from co-occurrence. Property/relation duplicates and
list order follow existing observation set semantics.

`Stored` and `Duplicate` trigger a full aggregate rebuild, so replay can repair
stale summaries after an interrupted refresh. Rejected events do not rebuild.
Batch recording reports every event and rebuilds once after accepted events:

```metta
(record-selected-blends! &observations &aggregates &config execution-2026-01 functional
  ((SelectedBlend generation-1-first (knife cutting) ())
   (SelectedBlend generation-1-second (knife kitchen) ())))
```

Empty batches and batches with only invalid/conflicting events leave aggregates
unchanged. Malformed list structure is rejected before writing. Semantic errors
in a well-formed batch are reported individually; valid events are retained, so
the batch is not an all-or-nothing transaction.

For hybrid candidates, also load `hybrid-search-observation-updates.metta` and
`candidate-evaluation.metta` (which owns scoring), then use:

```metta
(hs-record-selected-blend! &observations &aggregates &config
  execution-2026-01 generation-1-first functional selected-hybrid-candidate ())
(hs-record-selected-blends! &observations &aggregates &config execution-2026-01 functional
  ((SelectedCandidate generation-1-first selected-hybrid-candidate ())
   (SelectedCandidate generation-1-second other-selected-hybrid-candidate ())))
```

The adapter reads candidate property names. Degrees and possible worlds are not
occurrence weights. Callers supply the active perspective used for evaluation
and verified relations, if available. Lists must already contain only selected
candidates; this API does not compute a Pareto front or choose a selection policy.
The pure search loop does not automatically invoke these explicit effects.
Existing `memory.metta` persistence is unchanged.

Refreshed counts are immediately visible to retrieval, sampling, and scoring
using the same aggregate handle. Observation/aggregate layers may share a space.
Standard space operations introduce no SQLite dependency. This remains a
single-writer in-memory implementation until a PathMap adapter supplies durable
storage and transactions; concurrent publication and crash-safe commits remain
backend work.

```sh
sh PeTTa/run.sh habit_memory/tests/selected_blends_tests.metta
```
