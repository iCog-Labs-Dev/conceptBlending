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
enriched mappings built by `mappings.py`. `EnrichedCategoryFamily` keeps input,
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

## Space assembly

Property-level categories are built by `PerspectiveHomConstructor` from one `HomConstructionInput` per space. The
two input concepts exist in the knowledge base; the generic space and the colimit's blend do not.
`assembly.assemble_spaces` builds all four inputs (input A, input B, generic, blend).

* **Inputs.** The two source V-predicates, the colimit's blend V-predicate, the `(Generic A B)` property
  correspondences, the colimit's world clusters, and optionally an `EvidenceProvider`.
* **One universe.** `VMorphism` compares Hom-values literally, so the inputs and the generic space are rewritten
  through the world clusters (`world_clusters.WorldClusterMap`: first match, generic names first, unlisted worlds keep
  their name) before categories are built. The blend is already in blend worlds.
* **Authority.** A space's V-predicate decides its objects and supports; the provider supplies relations only. The
  generic space is discrete (identities only). The blend's relations are the input relations pushed forward along the
  colimit's property naming (`blend_property_name`, `colimit_naming`) with origin `GENERATED`.
* **Missing evidence.** Findings are `HomDiagnostic` records (`diagnostics.py`), never exceptions. A missing provider
  or missing relations leave the assembly incomplete; no correspondences, or a space without properties or worlds,
  block it (`AssembledSpaces.blocked`, `build_family()` refuses).

## Enriched mappings

`mappings.build_mappings(assembled, family)` builds six `EnrichedMapping` records in a `MappingSet`:
generic to A and B, A and B to blend, blend to A and B. Each mapping is checked for totality over its source
objects, endpoint existence, one shared universe, and Hom preservation for every ordered pair
(`VMorphism.enrichment_violations`). A `VMorphism` exists only when every check passed; otherwise the
mapping carries a `MappingStatus` (`valid`, `ambiguous`, `partial`, `unsupported`, `invalid`) and diagnostics.

Reconstruction maps are derived by inverting the forward map and are not assumed to be exact inverses
(`exact_inverse`). `MappingProvenance(ProvenanceSource, detail)` records whether a mapping rests on the generalizer,
the colimit, a derivation, or an external source; callers can supply their own through
`correspondence_provenance` and `colimit_provenance`.

## Comparison evidence

`comparison.build_comparison_evidence(mappings, comparisons, scope, witnesses)` returns:

* **Preservation** per forward mapping: every ordered source pair is `preserved`, `strengthened`, `weakened`,
  `transformed` or `unsupported` using the order `VMorphism` validation uses; blend-only relations are flagged
  emergent and lost relations are listed.
* **Reconstruction** per input: `strict` is whether the reverse map is a valid `VMorphism` (the only form
  `q-unpacking-op` accepts); the graded recoverability and functoriality values are evidence computed even when it is
  not.
* **Colimit verification**: `insufficient_evidence`, `failed_verification`, `compatible_cocone` or
  `scoped_colimit_verified`; only the last can be written as a `VColimit`. The candidate must be a cocone and the
  object-level quotient of the inputs (`quotient_failures`). Supplied comparison cocones get a mediator computed from
  their legs, never from name similarity. A supplier may also pass a `MediatorWitness`; it is checked against the
  legs and a bad one makes the evidence insufficient rather than failing the candidate. `ComparisonScope.comparisons`
  may name the cocones declared exhaustive; a different supplied set is `scope-mismatch`.

JSON artifacts: `hom-mappings/v1` and `hom-comparison-evidence/v1` (`mapping_serialization`). `serialization.quantale_to_metta` and
`object_label` are public so categories of plain objects (supplied comparison categories) serialize too.

## Enrichment stage and coherence

`enrichment.build_hom_enrichment(...)` runs assembly, construction, mappings and comparison and returns a
`HomEnrichmentResult` (`hom-enrichment-result/v1`) with status `COMPLETE` (all categories have relation evidence and the forward maps are
valid), `INCOMPLETE` (forward maps valid, some category has identities only) or `BLOCKED`.

* `result.category_terms()` are the MeTTa category terms vital-relation producers must build their families on.
* `result.optimality_artifacts_metta(external)` is the complete `OptimalityEnrichmentArtifacts` atom, or `()` when the
  Hom stage is blocked, no `ExternalOptimalityEvidence` is supplied, or a supplied family is not scoped on the
  generated category (`external_problems`).
* `coherence.py` derives weakness and coherence from the blend's Hom-values (`HOM_VALUE`, default) or from direct
  arrows (`INDIVIDUAL_MORPHISM`), and `semantic_pairs_metta` gives the `SemanticPair` evidence read by
  `hs-evaluate-coherence`. Which formulation hybrid search consumes is decided where it is benchmarked.
* `quantale_ops.support_degree` reduces a Hom-value to a scalar (zero when it holds in no world).

```python
result = build_hom_enrichment(
    perspective="functional_use", source_a=boat_text, source_b=car_text, blend=blend_text,
    property_mappings="((locomotion floats rolls))", world_clusters="((vehicle blended (boat car)))",
    provider=provider)                        # any EvidenceProvider, or None
result.status, result.verification_status
```
