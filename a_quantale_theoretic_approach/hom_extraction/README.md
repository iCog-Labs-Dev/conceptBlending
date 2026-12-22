# Property-level Hom extraction

This package is the Objective Two boundary for constructing perspective-aware
Hom-objects. At the current modeling level, the objects of each enriched
category are represented properties—not the parent concepts. Parent concepts
identify the input, generic, or blend space from which those properties came.

The production contract is:

```text
Hom(property_1, property_2) in ProductQuantale
```

The package reuses the framework's canonical `ProductQuantale`, `VCategory`,
and `VMorphism` implementations. It does not maintain a second quantale or
category model.

## Current issue boundary

Issue #122 establishes the source-neutral property, evidence, trace, request,
result, JSON, and MeTTa contracts. Issue #123 adds automatic,
perspective-aware input preparation. Properties are derived from
`has_scoped_property`, the logic universe and property support are derived from
`scoped_property_holds_in`, and binary `has_predicate` records are normalized
only when they connect two selected properties. Duplicate logical evidence is
joined without discarding provenance. Missing world support and unsupported
relation endpoints produce explicit incomplete or blocked results.

Issue #124 constructs the enriched categories. It provides:

1. direct-evidence aggregation with quantale join;
2. quantale-unit identity Hom-values;
3. composed Hom-values with quantale tensor;
4. deterministic, bounded, path-specific provenance traces;
5. normalization of input, generic, and blend spaces onto one world universe;
6. canonical enriched identity and composition validation; and
7. the versioned `hom-category-family/v1` JSON and corresponding MeTTa artifact.

`PerspectiveHomConstructor` accepts one `HomConstructionInput` per space. It
rebases every property and relation value onto the union universe before using
`HomBuilder`, so the resulting categories are immediately compatible with the
enriched mappings built by issue #125. `EnrichedCategoryFamily` keeps input,
generic, and candidate-blend roles explicit and can validate the normal
two-input/generic/blend construction shape.

Storage is isolated behind `EvidenceProvider`. The package includes adapters
for the canonical JSONL publication, typed V-predicate MeTTa documents, and the
immutable PathMap query surface. All adapters are checked against the same
backend-independent behavior suite.

## Automatic CLI

Canonical ingestion output is the default and does not require property or
world lists:

```bash
python3 -m a_quantale_theoretic_approach.hom_extraction.cli \
  /path/to/ingestion/current \
  --concept computer \
  --name ComputerFunctionalProperties \
  --perspective functional_use \
  --json /tmp/computer-homs.json \
  --metta /tmp/computer-homs.metta
```

Typed MeTTa uses `--provider metta`. PathMap uses `--provider pathmap` and
`--pathmap-cli /path/to/perspective-pathmap-prototype`; the adapter invokes only
the public `properties`, `worlds`, and `algebra` query commands.

## Compatibility CLI

Until issue #123 supplies properties and worlds automatically, the CLI accepts
explicit property names and support worlds:

```bash
python3 -m a_quantale_theoretic_approach.hom_extraction.cli \
  path/to/property-relations.metta \
  --provider raw \
  --name BirdProperties \
  --concept bird \
  --perspective taxonomic_kind \
  --properties feathered warm_blooded mobile \
  --world biological_world \
  --json /tmp/bird-homs.json \
  --metta /tmp/bird-homs.metta
```

`--objects` remains a deprecated alias for `--properties` so prototype commands
fail gracefully while callers migrate to the corrected terminology.

## Artifact semantics

Single-space JSON artifacts use `hom-extraction-result/v1`; construction-level
artifacts use `hom-category-family/v1`. Both preserve typed worlds, property
provenance, Hom traces, status, diagnostics, and source fingerprints.
MeTTa output embeds the standard form consumed by the enriched-category layer:

```metta
(VCategory SpaceName (Worlds ...) (properties ...)
  ((source_property target_property (Q (support_worlds ...) degree)) ...))
```

Missing ordered pairs are quantale bottom. Missing required input or failed
extraction is instead represented by an incomplete or blocked result; it is not
silently replaced with semantic-name similarity.
