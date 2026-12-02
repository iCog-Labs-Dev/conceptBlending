# PeTTa PathMap KB bridge

This optional foreign library exposes the adjacent perspective-sharded PathMap index to PeTTa
without routing queries through MORK's generic S-expression matcher.

## Prerequisites

This library depends on `perspective-pathmap-prototype` and **PathMap 0.4**.
See [`../pathmap-kb/README.md`](../pathmap-kb/README.md) for PathMap sibling checkout instructions.

Build it with:

```bash
bash build.sh
```

To make a PeTTa checkout discover the bridge, link this directory into the checkout and apply the
included loader patch:

```bash
ln -s /path/to/conceptBlending/a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb-ffi /path/to/PeTTa/pathmap_kb_ffi
git -C /path/to/PeTTa apply /path/to/conceptBlending/a_quantale_theoretic_approach/v-predicate-extraction-pipeline/prototype/pathmap-kb-ffi/petta-integration.patch
```

The patch only makes the optional library discoverable and registers its MeTTa functions; a
PeTTa checkout still works normally when the compiled library is absent.

PeTTa functions:

```metta
!(pathmap-open! spec-kb "/path/to/index")
!(pathmap-open-cached! spec-kb "/path/to/index" 8)
!(pathmap-open-overlay! spec-kb "/path/to/index" "/path/to/overlay.json" 8)
!(pathmap-open-snapshot! spec-kb "/path/to/snapshot-repository" 8)
!(pathmap-switch-snapshot! spec-kb generation-2026-11-26)
!(pathmap-overlay-apply! spec-kb $canonical-overlay-action-json)
!(pathmap-overlay-clear! spec-kb)
!(pathmap-cache-stats spec-kb)
!(pathmap-query-algebra spec-kb descriptive_property a2 sort)
!(pathmap-query-properties spec-kb descriptive_property a2)
!(pathmap-query-worlds spec-kb descriptive_property a2 cardiology)
!(pathmap-query-property-name spec-kb descriptive_property cardiology)
!(pathmap-query-perspective-relations spec-kb descriptive_property subperspective)
!(pathmap-build-specification spec-kb descriptive_property a2)
!(pathmap-build-specification-limited spec-kb descriptive_property a2 1000)
!(pathmap-query-worlds-filtered spec-kb descriptive_property a2 cardiology wordnet asserted spatial_context)
!(pathmap-close! spec-kb)
```

Every typed query also has a `-limited` form whose penultimate argument is the maximum number of
rows to return. A limit stops mapped-trie traversal immediately after that row; it does not first
construct the complete result in Rust. This is useful for exploratory or potentially broad
queries. The original functions remain unbounded and API-compatible.

Property-name queries use the reverse property index and return the concept, property, world, and
evaluation perspective. Perspective-relation queries accept `perspective-definition`,
`subperspective`, or `perspective-match` as their family. They make the hierarchy needed by
perspective-aware algorithms available through the same streaming ABI.

Every query also has a `-filtered` form with three final selector arguments: provenance source,
origin, and evaluation perspective. Use `*` or `any` for an unconstrained selector. Filtering is
performed while rows are streamed from the mapped trie, before they cross the FFI boundary.

`pathmap-open-cached!` sets a per-handle shard limit. The stats tuple reports cache hits, loads,
evictions, resident shards, and capacity, which makes memory-bound behavior directly testable.
`pathmap-open-overlay!` additionally attaches a durable mutable overlay. Its JSON actions use the
versioned Rust overlay contract and support upsert and retract operations without modifying the
immutable snapshot.

Snapshot repositories publish immutable indexes under versioned generation directories. Switching
the handle validates the selected generation, atomically updates `current`, and drops the handle's
old mmap/LRU store. Existing files are never modified in place, and switching back to an earlier
generation provides rollback.

The same query names with a `-detailed` suffix append a metadata term without changing the
legacy row shapes, for example `(metadata $provenance $origin $payload-provenance
$payload-origin)`. This exposes asserted/inferred/generated origin and both fact and signature
provenance to algorithms that need auditable results.

Property-world rows include both the world and its evaluation perspective:

```metta
(property-world process_information workstation spatial_context (stv 0.850 0.900) evidence_id)
```

The perspective used to select the shard remains the property's declaration perspective. This
keeps cross-perspective mappings available to specification building without losing the contextual
axis on which the world assertion was made.

The fused call can be used as the storage leaf of a PeTTa algorithm:

```metta
(= (build-indexed-algebraic-specification $concept $perspective)
   (pathmap-build-specification spec-kb $perspective $concept))
```

Use the fused operation on the hot path. The individual query operations are intended for
algorithms that need to customize or combine only part of the specification.

## Hot-path design

Queries use a typed Rust-to-SWI callback. The mapped trie emits one decoded row at a time as
borrowed byte slices and numeric truth values, and the C shim constructs the PeTTa list directly.
Rust therefore does not allocate a result-sized `Vec` before delivery. Predicate, axiom, and
operation payloads still require `sread/2`; their parsed terms are recorded in a process-wide cache
keyed by payload text, so a shared signature is parsed once even when it occurs in several
perspective shards.

Each open handle owns an `ImmutableShardStore`. Its shared symbol and payload dictionaries remain
memory-mapped, and its bounded LRU maps perspective shards only when queried. Mutable-overlay keys
are prepared separately: shadowed base rows are skipped during traversal and effective overlay
upserts are emitted deterministically afterward, without materializing the immutable result set.

On the 24-row `descriptive_property/a2` sample index, the warm fused query measured about 20 us,
versus about 1,276 us through the original text bridge and about 8 us for the Rust-only query.
These figures are machine-dependent. The first access to a perspective also pays the one-time
shard load, and the first occurrence of each structured payload pays its parse cost.

With the 1.4 GB full index, a five-perspective, 12-query workload dropped from about 42 seconds and
9.7 GiB peak memory to about 12 seconds and 3.1 GiB after sharing dictionaries per handle.

The index root must contain the `pathmap-kb/4` metadata, mapped symbol and payload dictionary
pairs, manifest, and serialized perspective shards produced by
`perspective-pathmap-prototype build`. The TSV dictionaries remain compatibility artifacts rather
than the typed query path's runtime representation.
