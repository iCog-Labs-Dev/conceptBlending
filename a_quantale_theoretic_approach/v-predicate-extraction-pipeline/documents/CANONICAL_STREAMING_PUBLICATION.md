# Canonical Streaming Publication & Manifest Specification

## 1. Overview & Architecture

Under Milestone [Issue #114](https://github.com/iCog-Labs-Dev/conceptBlending/issues/114) (`[Ingestion 3/5]`), the V-predicate ingestion pipeline implements memory-bounded streaming canonical output and atomic versioned generation publication under the `v-predicate/1` contract specification.

This architecture satisfies:
1. **Streaming Canonical Output**: Newline-delimited canonical JSON (`canonical_records.jsonl`) emitted alongside canonical MeTTa knowledge bases (`V_CASL_Facts.metta` and `V_PropertyWorldKB.metta`).
2. **Bounded-RAM Streaming & Validation (HE-09 & HE-13 Remediation)**: Eliminates both `FactRecord` list accumulation (`all_emitted_facts`) and $O(N)$ in-memory index sets/dicts (`_seen_keys`, `evidence_ids`, `pending_*_refs`) in favor of disk-backed SQLite B-tree indexes (`DiskKeySet` and `StreamingRecordValidator` with `PRAGMA cache_size = -4096` / `PRAGMA temp_store = FILE`), maintaining an $O(1)$ Python heap working set well below the 400 MB RSS budget across multi-million-record streams.
3. **Atomic Versioned Generation Publication (HE-11 & HE-12 Remediation)**: Every run builds a clean-slate snapshot from current pinned inputs inside an isolated workspace (`.work-<generation>-<pid>-<nonce>/payload/`), `fsync`s all files and directories, atomically renames the payload directory into `generations/<generation>/`, and commits the snapshot via a single atomic relative symlink swap (`current -> generations/<generation>`). Prior generations remain immutable for instant validation and rollback (`switch_generation` / `rollback_generation`).
4. **Backward-Compatible Intra-Generation Aliases**: Inside each published generation directory, `canonical_facts.jsonl`, `AlgebraicSpecificationKB.metta`, and `PropertyWorldKB.metta` are created as explicit relative symlinks to `canonical_records.jsonl`, `V_CASL_Facts.metta`, and `V_PropertyWorldKB.metta`.

---

## 2. Published Directory Layout & Artifacts

```text
<output_dir>/
  current -> generations/<generation>          # Single atomic symlink commit point
  generations/
    <generation>/
      canonical_records.jsonl                  # Primary canonical JSONL handoff file
      canonical_facts.jsonl -> canonical_records.jsonl
      V_CASL_Facts.metta                       # Primary CASL MeTTa KB
      AlgebraicSpecificationKB.metta -> V_CASL_Facts.metta
      V_PropertyWorldKB.metta                  # Primary Property-World KB
      PropertyWorldKB.metta -> V_PropertyWorldKB.metta
      quality_report.json                      # Deterministic semantic-quality audit report
      run_manifest.json                        # Generation-exact lineage & SHA-256 digests
```

| Artifact | Format | Description |
|---|---|---|
| `canonical_records.jsonl` | JSON Lines | Primary canonical newline-delimited JSON representation of all emitted facts in this generation. |
| `canonical_facts.jsonl` | Symlink Alias | Relative symlink to `canonical_records.jsonl` inside the generation directory. |
| `V_CASL_Facts.metta` | MeTTa | Canonical algebraic specification knowledge base (sorts, operations, signatures, predicates, axioms, perspectives). |
| `V_PropertyWorldKB.metta` | MeTTa | Canonical property-to-possible-world knowledge base (properties, worlds, perspective matches). |
| `AlgebraicSpecificationKB.metta` | Symlink Alias | Relative symlink to `V_CASL_Facts.metta` inside the generation directory. |
| `PropertyWorldKB.metta` | Symlink Alias | Relative symlink to `V_PropertyWorldKB.metta` inside the generation directory. |
| `quality_report.json` | JSON | Deterministic semantic-quality report (`quality-report/1`) covering validation counts, dedup/conflicts, provenance/origin coverage, perspective & cross-perspective mappings, relation coverage, truth-value audit, and adapter breakdowns. |
| `run_manifest.json` | JSON | Cryptographic execution manifest linking generation outputs, source artifacts, SHA-256 checksums, byte sizes, and validation status. |

---

## 3. Streaming Sinks & `DiskKeySet`

### `DiskKeySet`
Located in `python/ingestion/sinks.py`:
- Uses stdlib `sqlite3` backed by a temporary file (`tempfile.TemporaryDirectory`) with `PRAGMA journal_mode = OFF`, `PRAGMA synchronous = OFF`, `PRAGMA temp_store = FILE`, `PRAGMA cache_size = -2048` (2 MiB RAM cap), and `PRAGMA locking_mode = EXCLUSIVE`.
- Batches transactions (`isolation_level=None`, explicit `BEGIN`/`COMMIT` every 5,000 keys).
- Exposes `contains_or_add(key: str) -> bool`, `.flush()`, `.close()`, context manager support, and `weakref.finalize` cleanup.

### `JsonlFileSink`
Located in `python/ingestion/sinks.py`:
- Inherits from `_BufferedDiskDedupSink` (`BaseSink`).
- Buffers JSON records up to `buffer_size` (default: 1000) and writes with `fcntl.flock` locking (with optional `fsync_on_flush`).
- Accepts `deduplicate: bool = True`. Standalone instances use `DiskKeySet` (streaming existing keys on open); `MultiSourceOrchestrator` passes `deduplicate=False` because `StreamingRecordValidator` enforces uniqueness globally in SQLite.
- Serializes fact records via `fact_to_dict()` ensuring all `str, Enum` objects (`Perspective`, `FactKind`, `FactOrigin`) map to standard JSON primitives.

### `MettaFileSink`
Located in `python/ingestion/sinks.py`:
- Inherits from `_BufferedDiskDedupSink` (`BaseSink`).
- Supports streaming buffered writes with configurable `buffer_size` (default: 1000) and `fcntl.flock` locking.
- Uses `DiskKeySet` when `deduplicate=True`, or omits duplicate tracking when `deduplicate=False`.

---

## 4. Disk-Backed `StreamingQualityValidator`, `quality_report.json`, & Snapshot Auditing

Located in `python/ingestion/quality.py` (re-exported via `StreamingRecordValidator` in `python/ingestion/orchestrator.py`):
- `StreamingQualityValidator(db_path=None, batch_size=5000, strict_unique=True)` stores validation state in an isolated SQLite database (`index.sqlite`) outside the staged payload directory with `PRAGMA cache_size = -4096` (4 MiB RAM cap) and `PRAGMA temp_store = FILE`:
  - `seen_evidence(evidence_id TEXT PRIMARY KEY, content_sha256 TEXT NOT NULL)` — content-aware deduplication (`strict_unique=False` deduplicates identical `evidence_id` + `content_sha256` payloads and rejects differing-content conflicts with `ContractValidationError`; `strict_unique=True` rejects any duplicate).
  - `op_edges(edge_id TEXT PRIMARY KEY)`
  - `pred_edges(edge_id TEXT PRIMARY KEY)`
  - `prop_decls(property_id TEXT PRIMARY KEY, concept, perspective, property_name)`
  - `pending_op_sigs(evidence_id, edge_id)`
  - `pending_pred_sigs(evidence_id, edge_id)`
  - `pending_pw_refs(evidence_id, property_id, eval_perspective)`
  - `predicate_heads(head TEXT PRIMARY KEY, count INTEGER NOT NULL)`
- Per-record contract validation checks symbol syntax (`_SYMBOL`), primary edge equality (`evidence_id == edge_id`), finite `[0, 1]` `TruthValue`, non-empty `Provenance` fields + valid `FactOrigin`, strict source-lineage binding (`expected_source=src_key` during orchestrator streaming; `allowed_sources=set(manifest["sources"])` across JSONL and `.metta` provenance lines during `audit_snapshot()`), generated-world origin invariant, canonical `snake_case` `Perspective` & role bindings, and balanced MeTTa expressions.
- `finalize_validation()` executes bounded SQL `LEFT JOIN ... WHERE ... IS NULL LIMIT 20` queries via `.fetchmany(20)`, aggregates `cross_perspective_mappings` via `JOIN prop_decls`, and computes bounded predicate-head reporting (`distinct_predicate_heads`, `predicate_head_limit=256`, `predicate_heads_truncated`, and Top-256 `predicate_heads` via `ORDER BY count DESC, head ASC LIMIT 256`) so both streaming and report emission remain strictly $O(1)$ RAM even under high-cardinality `PredicateFact` streams.
- `build_quality_report()` generates deterministic `quality_report.json` (`report_version="quality-report/1"`, `sort_keys=True`, zero timestamps or nonces), written and `fsync`-ed inside `generations/<gen>/` before `run_manifest.json` and `current` pointer switching.
- `audit_snapshot(snapshot_dir, *, expected_artifacts=None, strict=True)` streams `canonical_records.jsonl`, `V_CASL_Facts.metta`, and `V_PropertyWorldKB.metta` through bounded SQLite parity and validation indexes (`PRAGMA cache_size = -4096`), verifies `run_manifest.json` SHA-256 digests and byte sizes, and detects stale source artifacts when `expected_artifacts` is supplied.
- `MultiSourceOrchestrator.validate_generation(output_dir, generation)` verifies generation naming safety, manifest contract/status fields, `quality_report.json` integrity, byte sizes, and 64-char SHA-256 digests of every declared file.
- `MultiSourceOrchestrator.switch_generation(output_dir, generation)` (aliased as `rollback_generation`) validates the target generation and atomically swaps `<output_dir>/current` via `os.replace` + `fsync`.

---

## 5. Execution Manifest Specification (`run_manifest.json`)

The manifest records deterministic metadata for every published generation:

```json
{
  "contract_version": "v-predicate/1",
  "pipeline_version": "1.0.0",
  "generation": "gen-20261201T180000Z-1a2b3c4d",
  "generated_at": "2026-12-01T18:00:00+00:00",
  "validation": {
    "status": "PASSED",
    "error_count": 0
  },
  "quality_summary": {
    "accepted_facts": 230,
    "rejected_facts": 0,
    "duplicates_deduplicated": 0,
    "duplicate_conflicts": 0,
    "unresolved_references": 0,
    "stale_sources_count": 0
  },
  "summary": {
    "total_facts_emitted": 230,
    "total_casl_facts": 74,
    "total_property_world_facts": 156,
    "total_jsonl_facts": 230,
    "sources_count": 5
  },
  "sources": {
    "conceptnet": {
      "source_name": "conceptnet",
      "version": "5.7.0",
      "license": "CC-BY-SA 4.0",
      "uri": "https://conceptnet.s3.amazonaws.com/downloads/2019/edges/conceptnet-assertions-5.7.0.csv.gz",
      "artifact": {
        "provenance_type": "FIXTURE",
        "sha256_checksum": "...",
        "byte_size": 12345
      },
      "facts_emitted": 46,
      "casl_facts": 10,
      "property_world_facts": 36,
      "jsonl_facts": 46,
      "raw_records": 46,
      "normalized_records": 46
    }
  },
  "output_files": [
    {
      "filename": "canonical_records.jsonl",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/canonical_records.jsonl",
      "size_bytes": 45000,
      "sha256": "..."
    },
    {
      "filename": "canonical_facts.jsonl",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/canonical_facts.jsonl",
      "size_bytes": 45000,
      "sha256": "..."
    },
    {
      "filename": "V_CASL_Facts.metta",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/V_CASL_Facts.metta",
      "size_bytes": 18000,
      "sha256": "..."
    },
    {
      "filename": "V_PropertyWorldKB.metta",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/V_PropertyWorldKB.metta",
      "size_bytes": 27000,
      "sha256": "..."
    },
    {
      "filename": "AlgebraicSpecificationKB.metta",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/AlgebraicSpecificationKB.metta",
      "size_bytes": 18000,
      "sha256": "..."
    },
    {
      "filename": "PropertyWorldKB.metta",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/PropertyWorldKB.metta",
      "size_bytes": 27000,
      "sha256": "..."
    },
    {
      "filename": "quality_report.json",
      "path": ".../generations/gen-20261201T180000Z-1a2b3c4d/quality_report.json",
      "size_bytes": 7300,
      "sha256": "..."
    }
  ]
}
```

---

## 6. CLI Usage

The ingestion CLI (`python/ingestion/ingest_cli.py`) supports:

```bash
# Ingest all sources and publish all formats (default)
python3 python/ingestion/ingest_cli.py --sources all --format all

# Ingest with an explicit generation identifier
python3 python/ingestion/ingest_cli.py --sources all --generation release-v1

# Ingest only MeTTa outputs
python3 python/ingestion/ingest_cli.py --sources all --format metta

# Ingest only canonical JSONL
python3 python/ingestion/ingest_cli.py --sources conceptnet --format jsonl

# Validate stream without promoting to target directory
python3 python/ingestion/ingest_cli.py --sources all --dry-run

# Audit an existing published snapshot directory (or current/ generation)
python3 python/ingestion/ingest_cli.py --audit-snapshot kb/generated
```
