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

Issue #122 establishes:

1. versioned request, property, evidence, trace, and result contracts;
2. explicit complete, incomplete, and blocked outcomes;
3. quantale-unit identity Hom-values;
4. direct-evidence aggregation with quantale join;
5. composed Hom-values with quantale tensor;
6. canonical enriched identity and composition validation;
7. bounded evidence-path provenance; and
8. deterministic JSON and PeTTa-compatible MeTTa output.

The raw Concept AtomSpace reader is a compatibility adapter. Automated
property/world preparation, evidence normalization from all providers, and the
PathMap reader belong to issue #123.

## Compatibility CLI

Until issue #123 supplies properties and worlds automatically, the CLI accepts
explicit property names and support worlds:

```bash
python3 -m a_quantale_theoretic_approach.hom_extraction.cli \
  path/to/property-relations.metta \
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

JSON artifacts use `hom-extraction-result/v1` and preserve typed worlds,
property provenance, Hom traces, status, diagnostics, and source fingerprint.
MeTTa output embeds the standard form consumed by the enriched-category layer:

```metta
(VCategory SpaceName (Worlds ...) (properties ...)
  ((source_property target_property (Q (support_worlds ...) degree)) ...))
```

Missing ordered pairs are quantale bottom. Missing required input or failed
extraction is instead represented by an incomplete or blocked result; it is not
silently replaced with semantic-name similarity.
