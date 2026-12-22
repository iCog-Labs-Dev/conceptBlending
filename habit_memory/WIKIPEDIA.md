# Small Wikipedia observation extractor

This offline MVP consumes a JSON array of presegmented English Wikipedia
sentences. The small sample in `tests/fixtures/wikipedia_sample.json` contains
short excerpts inspected from https://en.wikipedia.org/wiki/Knife and
https://en.wikipedia.org/wiki/Bird. These are frozen local excerpts, not a
downloaded corpus or an annotated benchmark. Preserve Wikipedia attribution
and licensing when collecting a larger corpus. No article revision was pinned
for this initial sample; production ingestion should provide revision IDs.

Each input unit requires `url`, `sentence_id`, and `text`; `revision` is optional.
Sentence boundaries are supplied by the corpus preparation stage. This step
does not fetch articles, parse HTML/wikitext, or perform sentence segmentation.

## Interface

Load the usual perspective/observation modules, `wikipedia_extraction.metta`,
and `wikipedia_extraction.py` once. Supply the loaded Concept AtomSpace and
configuration space:

```metta
(import-wikipedia-sample! &observations &config &concepts "/absolute/path/sample.json")
(rebuild-habit-aggregates! &observations &aggregates)
(save-habit-pathmap! "/absolute/path/habits.paths" &observations &aggregates)
```

The result contains observation statuses plus extraction diagnostics. The
extractor uses explicit Concept/Property declarations and symbolic binary-edge
endpoints from the supplied Concept AtomSpace, never an internal concept list.
It matches longest known terms (underscores represent word boundaries), then
resolves directed FormOf/Synonym chains using the same conservative policy as
the structured importer. Ambiguous/cyclic aliases are flagged and omitted.
It does not guess unknown concepts, perform stemming, or infer plural forms;
add real FormOf assertions to the vocabulary. The sample vocabulary in tests is
a small Concept AtomSpace fixture; the large production vocabulary is not bundled.

Recognized cues between adjacent known mentions are `is/are used for` (UsedFor),
`is/are part of` (PartOf), and `is a`, `is an`, `are` (IsA). Perspectives come
from configurable RelationPerspective facts. Detected relations are grouped into
one observation per source sentence and perspective, with their endpoint concepts.
If no configured relation is recognized, two or more canonical mentions produce
general co-occurrence. Relationless sentences are never treated as typed evidence.
Negation, selected modal cues, quotation marks, or question marks suppress typed
extraction for that sentence. These heuristics are deliberately limited: they
are not a general parser, coreference resolver, or measured precision guarantee.
Unmatched words are ignored; insufficient evidence and unresolved aliases are
reported. Manual evaluation is needed before increasing corpus size.

## Provenance and duplicate semantics

A deterministic SHA-256 source ID includes URL, optional revision, sentence ID,
and exact sentence text. Replays are duplicates; a revised source unit is new
evidence. Avoid ingesting multiple overlapping copies of the same corpus under
different sentence IDs. Old revisions are retained, not retracted automatically.
The observation ID also includes its perspective. `WikipediaSource` facts retain
the source ID, article URL, and exact text; retain the original corpus manifest
to recover revision and sentence IDs. These source facts are included in PathMap
checkpoints. No downloaded page text is executed as MeTTa code.

## Validation

```sh
python3 -B -m unittest habit_memory.tests.test_wikipedia_extraction -v
```

Tests cover the real short sample, FormOf normalization, ambiguous/cyclic
aliases, configurable perspectives, negation/modality, missing evidence,
repeat imports, aggregate retrieval, and source-reference checkpoint restoration.
Synthetic sentences in negative tests are test cases, not Wikipedia quotations.
