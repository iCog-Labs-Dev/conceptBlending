# Relation review and frozen comparison

## Label review

The five missed development relations were reviewed against the frozen source
text, without changing their labels: hammer HasA head/handle; screwdriver UsedFor
turning_screws; scissors UsedFor cutting; knife UsedFor throwing. Generic statements
describe habitual associations, not a claim about every instance. No relation is
inferred from the Bicycle modal quantity statement. The Bird sentence stays
general co-occurrence. Agent review is not independent human adjudication.

The implementation adds only bounded patterns for these cases: consist(s) of
with a short coordinated part list, usually used for, a definition's comma-delimited
manual/powered use clause, and designed and weighted for. Negation/modal/quotation
blocking remains unchanged. Alternatives and semicolon boundaries do not propagate
HasA to the next mention. These are limited surface rules, not dependency parsing.

## Separate sample

Four new passages come from Chisel, Saw, Axe, and Shovel, with no article overlap
with the eight-unit development set. Rules were frozen before examining these
passages and were not tuned after scoring them. Explicit fixture Concept AtomSpace
labels cover their known mentions. Saw alternative parts are not simultaneous
HasA labels; Shovel coordinated activities are separate UsedFor labels.

This is an article-disjoint, agent-labeled diagnostic holdout, not a blind or
independently annotated benchmark. It is small and tool-focused and contains no
natural negative-relation controls. Synthetic negative controls are separate unit
tests. Article revisions are not pinned; excerpts and URLs are frozen locally.

| Metric | Development before | Development after | Held-out before | Held-out after |
| --- | --- | --- | --- | --- |
| Typed precision | 3/3 (100%) | 8/8 (100%) | 3/3 (100%) | 3/3 (100%) |
| Typed recall | 3/8 (37.5%) | 8/8 (100%) | 3/8 (37.5%) | 3/8 (37.5%) |
| Typed-unit coverage | 3/8 (37.5%) | 6/8 (75%) | 3/4 (75%) | 3/4 (75%) |
| Any-observation coverage | 8/8 (100%) | 8/8 (100%) | 4/4 (100%) | 4/4 (100%) |
| Retained-concept recall | 18/22 (81.8%) | 18/22 (81.8%) | 9/16 (56.25%) | 9/16 (56.25%) |

No false positives occurred in either small sample. Three held-out predictions
are insufficient to support a broad precision claim. Development recovery did
not generalize to the new wording: two nested Axe structural relations and three
coordinated Shovel actions remain missed. This step deliberately leaves those
cases untouched. Endpoint-only typed observations still drop other mentions.

## Reproduce

Baseline source is the extractor at commit
`a5b28e953ba8e2436f5c74bf465680847a5c05c2`. The comparison report records baseline
and updated source SHA-256 values and per-unit errors. To regenerate:

```sh
git show a5b28e953ba8e2436f5c74bf465680847a5c05c2:habit_memory/wikipedia_extraction.py > /tmp/habit-wikipedia-baseline.py
python3 -B -m habit_memory.compare_wikipedia --baseline-source /tmp/habit-wikipedia-baseline.py --output habit_memory/wikipedia_comparison_report.json
python3 -B -m unittest habit_memory.tests.test_wikipedia_relation_rules -v
```

The original baseline report is retained. No sampling, scoring, observation
identity, or checkpoint behavior was changed in this step.

## Objective 3 status

KR1 representation: functional two-layer, perspective-aware prototype implemented,
including checkpoint persistence; backend-native habit queries and scale validation
remain. KR2 ingestion: structured assertions, selected history, and small Wikipedia
samples implemented; broad corpus ingestion, WikiHow, and independent quality
validation remain. KR3 querying/manipulation: four retrieval operations, strengths,
duplicate/conflict handling, update and refresh implemented at prototype scope;
performance validation remains. KR4 integration: explicit perspective-aware sampling,
scoring and selected-candidate interfaces implemented; automatic full-search updates
and comparative experiments demonstrating benefit remain. These are not four fully
closed KRs, and a numeric completion percentage would not be evidence-based.

Next: independent label review and a larger, versioned held-out set with natural
negative examples. Keep the present holdout frozen; if its missed patterns are used
for development later, evaluate any changes on a new untouched test set.
