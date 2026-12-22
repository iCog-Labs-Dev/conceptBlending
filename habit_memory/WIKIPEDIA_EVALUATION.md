# Wikipedia diagnostic baseline

The frozen labeled sample has eight units from six English Wikipedia articles:
Knife, Bird, Hammer, Screwdriver, Scissors, and Bicycle. It expands the previous
two-unit sample fourfold. Some units are explicitly marked short excerpts rather
than complete sentences. URLs identify source articles; sentence IDs and exact
text preserve the local sample. Revisions are not pinned. Short excerpts were
checked against the linked articles; they are not synthetic paraphrases.

Labels were manually assigned by the implementing agent, not generated from
extractor predictions. They require independent human review. This is a small,
purposive development sample with a fixture Concept AtomSpace, not a held-out
benchmark or evidence of production-level precision. Synthetic metric tests are
kept outside the corpus. The extractor was not tuned in this evaluation step.

## Annotation policy

Gold concepts include all explicit concepts recognized by the fixture vocabulary,
after directed FormOf normalization. Relations represent asserted semantic
relations even where the extractor does not support the surface form. Quantified
modal bicycle text is co-occurrence only. The Bird sentence is labeled general
co-occurrence rather than inferring a bird capability from its systems.
Tool-use labels normalize the explicitly described action, e.g. turning_screws.

Relations are scored as exact `(perspective, subject, relation, object)` sets per
source unit: wrong direction or perspective counts as a false positive and a
missed gold relation. Counts are micro-aggregated; duplicate source units are
rejected. Precision is undefined (`null`) when there are no predictions, rather
than being reported as perfect.

Observed-concept metrics measure concepts retained in emitted observations,
not every detected intermediate mention. Typed observations currently retain
only relation endpoints, so some detected mentions disappear from output.
Observation coverage is the fraction of units producing any observation;
typed coverage is the fraction producing a typed relation. General co-occurrence
coverage must not be mistaken for successful relation extraction.

## Baseline results

| Measure | Result |
| --- | --- |
| Typed relation precision | 3/3 = 100% |
| Typed relation recall | 3/8 = 37.5% |
| Observation coverage | 8/8 = 100% |
| Typed-unit coverage | 3/8 = 37.5% |
| Observed-concept precision | 18/18 = 100% |
| Observed-concept recall | 18/22 = 81.8% |

Only three typed predictions support the precision estimate. Missing relations:
two hammer HasA relations, screwdriver UsedFor turning_screws, scissors UsedFor
cutting, and knife UsedFor throwing. Missing retained concepts are force, object,
surface, and turning_screws. See the JSON report for per-unit errors.

## Reproduce

```sh
python3 -B -m habit_memory.evaluate_wikipedia --corpus habit_memory/tests/fixtures/wikipedia_labeled.json --vocabulary habit_memory/tests/fixtures/wikipedia_evaluation_vocabulary.metta --configuration habit_memory/perspective_config.metta --output habit_memory/wikipedia_evaluation_report.json
python3 -B -m unittest habit_memory.tests.test_wikipedia_evaluation -v
```

Next: review these labels with the team, then improve the missing relation
patterns and evaluate on a separate, larger held-out sample. Keep a frozen
vocabulary and extractor version with each report. Do not interpret improved
scores on this same development sample as independent validation.
