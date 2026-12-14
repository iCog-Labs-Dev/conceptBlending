# Five-Source Ingestion Readiness Report (Issue #116)

- **Contract Version**: `v-predicate/1`
- **Readiness Schema Version**: `readiness-report/1`
- **Parent / Issue Scope**: Issue `#116` (`[Ingestion 5/5] Run the full-scale five-source readiness evaluation`, Parent `#111`)
- **Integration Readiness Verdict**: **READY FOR DOWNSTREAM PATHMAP INTEGRATION** (`mode: full_scale_production`, `integration_ready: true` across identical unbounded five-source `Run 1 == Run 2`)

---

## 1. Executive Summary

This report documents the empirical readiness evaluation of the five canonical knowledge adapters (`wordnet`, `gene_ontology`, `chebi`, `openmath`, `conceptnet`) operating strictly on the storage-neutral canonical handoff (`canonical_records.jsonl`, `V_CASL_Facts.metta`, `V_PropertyWorldKB.metta`, `quality_report.json`, and `run_manifest.json`) prior to PathMap integration (`0` edits to `prototype/pathmap-kb*`).

Both an offline five-source baseline (`mode: fixture_baseline`, `integration_ready: false`) and a complete, identical unbounded five-source live repeat (`Run 1 == Run 2`, `2,483,828` canonical facts per run across all five production datasets) ran to completion and passed every contract, pinning, determinism, provenance, reference-integrity, and domain/cross-perspective gate:

1. **Concrete Five-Source Snapshot Pinning (`pinned_sources.json`)**: All five sources—including `gene_ontology` (`releases/2026-07-26`) and `chebi` (`chebi/258`)—are pinned concretely by upstream `source_uri`, exact `version`, `license`, and 64-character SHA-256 digest (`pin_status: MATCHED`, `pin_errors: []` on both Run 1 and Run 2), with zero rolling-release bypasses and zero silent fixture fallback on `download=True`.
2. **Deterministic Full-Scale Repeat (`Run 1 == Run 2`)**: Executing the exact same unbounded five-source configuration (`download=True`, `sources=all`, `wordnet_full_traversal=True`, `limit_per_source=None`, `conceptnet_limit=None`, concrete pins enforced) twice to completion produced **bit-for-bit identical SHA-256 checksums** across all four canonical artifacts (`canonical_records.jsonl`, `V_CASL_Facts.metta`, `V_PropertyWorldKB.metta`, and `quality_report.json`) at `2,483,828` accepted facts per run (`2,626,805,384` bytes total per run).
3. **Full Provenance & Zero Unresolved References**: Both runs recorded `accepted_facts == 2,483,828`, `rejected_facts == 0`, `duplicates_deduplicated == 1`, `duplicate_conflicts == 0`, `unresolved_references == 0`, `stale_sources_count == 0`, and `missing_or_invalid_records == 0`.
4. **Domain & Cross-Perspective Semantics**: All `13/13` probes in `DEFAULT_FIVE_SOURCE_PROBES` (Mathematics, Biology including `structural_composition->spatial_context`, Chemistry, and Commonsense) passed on both Run 1 and Run 2, alongside `38,092` strict cross-perspective mappings (`4,077` `structural_composition->spatial_context`, `23,974` `behavioral_process->spatial_context`, `10,041` `functional_use->spatial_context`).
5. **CLI Preservation & CI Separation**: Ordinary `ingest_cli.py` execution preserves `--output-dir` default `kb/generated`, while `--evaluate-readiness` isolates its default workspace to an ephemeral system temporary directory. Ordinary CI ([ci_cd_pipeline.yml](../../../.github/workflows/ci_cd_pipeline.yml)) stays fast, offline, and synchronized 1-to-1 with local `.git/hooks/pre-push`, while full-data runs live in [full_scale_ingestion_readiness.yml](../../../.github/workflows/full_scale_ingestion_readiness.yml).

---

## 2. Concrete Pinned Source Snapshots ([pinned_sources.json](../benchmarks/pinned_sources.json))

### 2.1 Production Snapshot Pins (Enforced Across Both Run 1 & Run 2)

| Source | Concrete Version | License | Archive Bytes | Download Time (s) | Pinned Production SHA-256 (`status: MATCHED`) |
| :--- | :--- | :--- | ---: | ---: | :--- |
| `wordnet` | `3.0` | `WordNet-3.0` | `10,775,600` | `27.12` | `cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59` |
| `gene_ontology` | `releases/2026-07-26` | `CC-BY-4.0` | `36,726,956` | `12.08` | `d3593751d885ca160b2ab7baf6c7eccd88ca3c4599f79436c674bad661095ff0` |
| `chebi` | `chebi/258` | `CC-BY-4.0` | `55,509,912` | `52.87` | `9781e4b1df7139a43a8a7cafacc4432361eec70514aa48594150ad762a6e5408` |
| `openmath` | `2.0` | `OpenMath-2.0` | `16,459` | `1.92` | `ca83cbb31291be094651a78122a302db38e0c37f9c1b93cd174ef3581f11357b` |
| `conceptnet` | `5.7.0` | `CC-BY-SA-4.0` | `497,963,447` | `543.44` | `accd65fe94038584295574ddc26e1500c1919c8c4532bf771811cafd0948af7e` |

### 2.2 Bundled Offline Fixture Pins

| Source | Fixture Path | Fixture Version | Byte Size | Accepted Facts | Verified Fixture SHA-256 |
| :--- | :--- | :--- | ---: | ---: | :--- |
| `wordnet` | `fixtures/wordnet_sub.json` | `3.0` | `1,302` | `94` | `8061bde953b3f189bdac2c09c29754ed546f90bb984d4c14cf47425af4c1a30c` |
| `gene_ontology` | `fixtures/bioenergetics_sub_go.obo` | `releases/2026-11-01` | `2,266` | `20` | `1468518799d4bf81ee4f94de13a4ec82d0df1ee2d3b1732dd6c1bc8aee69784a` |
| `chebi` | `fixtures/phenol_sub_chebi.obo` | `releases/2026-11-01` | `2,029` | `43` | `f8c39b6dc3ed872f2c15909128a778b3c8f39e34ef59418ec1757047508fb89b` |
| `openmath` | `fixtures/group_theory_sub_openmath.ocd` | `2.0` | `4,071` | `58` | `950c3499c89de315681316977dac71da2d2662224c743b61e4a8d280be268e1e` |
| `conceptnet` | `fixtures/conceptnet_sub.json` | `5.7.0` | `2,671` | `15` | `0dc24334d2e936f779272309e5f99bd29f8c0b231cb37333d041d0b28def718a` |

---

## 3. Full Unbounded Five-Source Repeat & Baseline Telemetry

### 3.1 Single-Pass Unbounded Adapter Streaming Speed (No SQLite Validation Overhead)

| Source | Traversal Scope | Streamed Count | Wall-Clock Elapsed (s) | Notes |
| :--- | :--- | ---: | ---: | :--- |
| `wordnet` (`seed`) | 4 curated seed nouns | `76` | `24.99` | Includes zip extraction / SHA-256 verify |
| `wordnet` (`full`) | All noun synsets (`--full-wordnet`) | `689,436` | `140.15` | Deterministic sorted `hypernyms` / `meronyms` / `hyponyms` |
| `gene_ontology` | Complete `go.obo` (`releases/2026-07-26`) | `149,818` | `19.66` | Complete OBO ontology stream |
| `chebi` | Complete `chebi_lite.obo` (`chebi/258`) | `1,285,783` | `110.55` | Complete Lite ontology stream |
| `openmath` | Complete `group1.ocd` (`2.0`) | `80` | `0.01` | Monoids & group axioms Content Dictionary |
| `conceptnet` | Complete `34M`-row `.csv.gz` (`limit=None`) | `358,712` | `727.76` | Post lazy-JSON filter optimization (vs `716.52s` just for `100k` pre-optimization) |

### 3.2 Identical Full Unbounded Five-Source Repeat (`Run 1 == Run 2`, `2,483,828` Facts/Run)

Executed cleanly across both isolated subprocess runs (`sources=all`, `download=True`, `wordnet_full_traversal=True`, `limit_per_source=None`, `conceptnet_limit=None`, concrete pins enforced, all `13` probes evaluated):

| Metric | Run 1 (`readiness-run-1-63aeb261`) | Run 2 (`readiness-run-2-63aeb261-clean`) | Determinism / Audit Status |
| :--- | ---: | ---: | :--- |
| **Classification (`mode` / `integration_ready`)** | `full_scale_production` / `true` | `full_scale_production` / `true` | **PASSED** (`pin_errors: []` on both) |
| **End-to-End Timing** | `20:49 -> 22:28` wall (`~65 min` ingest + `~34 min` audit) | `22:28 -> 01:39` ingest/publish + `175.64s` probes + `~34 min` audit | Both completed cleanly under disk-backed SQLite (`4 MB` cache) |
| **Memory Profile (`RSS` / `VmHWM`)** | `463,592 KiB` (`452.7 MiB` during `run_1` streaming) | `584,828 KiB` (`571.1 MiB` verification process peak) | Strictly bounded $O(1)$ working set |
| **`wordnet` (`3.0` full)** | `689,436` raw -> `689,435` JSONL (`83,491` CASL / `605,944` PW) | `689,436` raw -> `689,435` JSONL (`83,491` CASL / `605,944` PW) | Identical (`1` duplicate deduplicated) |
| **`gene_ontology` (`releases/2026-07-26`)** | `149,818` raw -> `149,818` JSONL (`73,634` CASL / `76,184` PW) | `149,818` raw -> `149,818` JSONL (`73,634` CASL / `76,184` PW) | Identical |
| **`chebi` (`chebi/258`)** | `1,285,783` raw -> `1,285,783` JSONL (`410,023` CASL / `875,760` PW) | `1,285,783` raw -> `1,285,783` JSONL (`410,023` CASL / `875,760` PW) | Identical |
| **`openmath` (`2.0`)** | `80` raw -> `80` JSONL (`15` CASL / `65` PW) | `80` raw -> `80` JSONL (`15` CASL / `65` PW) | Identical |
| **`conceptnet` (`5.7.0` full unbounded)** | `358,712` raw -> `358,712` JSONL (`350,279` CASL / `8,433` PW) | `358,712` raw -> `358,712` JSONL (`350,279` CASL / `8,433` PW) | Identical |
| **Total Canonical Facts** | **`2,483,828`** (`917,442` CASL / `1,566,386` PW) | **`2,483,828`** (`917,442` CASL / `1,566,386` PW) | **`0` rejected / `0` conflicts / `0` unresolved** |
| **`canonical_records.jsonl` (`1,480,623,174` B)** | `05f888c79a99be180dd6636caf3e69b2c96541511f96ddf8611fc2c93ade53b2` | `05f888c79a99be180dd6636caf3e69b2c96541511f96ddf8611fc2c93ade53b2` | **EXACT SHA-256 MATCH** |
| **`V_CASL_Facts.metta` (`405,184,022` B)** | `71adddcd390c2c481b4e8b86185e1f6e3eade0718eba65df22594d5a24af2842` | `71adddcd390c2c481b4e8b86185e1f6e3eade0718eba65df22594d5a24af2842` | **EXACT SHA-256 MATCH** |
| **`V_PropertyWorldKB.metta` (`740,989,955` B)** | `51cdd6c17dbdc5e8265caf7491ed9052f2e55f57e3dba0e3dc078e71425f64c2` | `51cdd6c17dbdc5e8265caf7491ed9052f2e55f57e3dba0e3dc078e71425f64c2` | **EXACT SHA-256 MATCH** |
| **`quality_report.json` (`8,233` B)** | `d49ecef68b870dc34478d0e2504abc1bde5651f96ca830571b716ff3583b478f` | `d49ecef68b870dc34478d0e2504abc1bde5651f96ca830571b716ff3583b478f` | **EXACT SHA-256 MATCH** |
| **`run_manifest.json` Size** | `7,073` bytes | `7,121` bytes | Generation/timestamp-only delta |
| **Total Output Size** | `2,626,812,457` B (`~2.45 GiB`) | `2,626,812,505` B (`~2.45 GiB`) | Verified across `5` files |
| **Domain Probes (`13/13`)** | `all_passed: true` | `all_passed: true` (`175.64s`) | Exact match across all 4 domains |

### 3.3 Offline Five-Source Readiness Baseline (`download=False`)

Executed via `ingest_cli.py --evaluate-readiness --sources all`:
- **Classification**: `status: PASSED`, `mode: fixture_baseline`, **`integration_ready: false`** (strictly non-ready because `download=False` and `wordnet_full_traversal=False`).
- **Metrics**: `0.2347s` (Run 1) / `0.2279s` (Run 2), Peak RSS `27,172 KiB` / `27,264 KiB` (`~26.6 MiB`), `230` facts (`94` WN + `20` GO + `43` ChEBI + `58` OM + `15` CN; `74` CASL / `156` PW), `232,543` output bytes.
- **Canonical Determinism (`Run 1 == Run 2`)**: `canonical_records.jsonl` (`1f1a6f2bc447...`), `V_CASL_Facts.metta` (`5b24d20765e2...`), `V_PropertyWorldKB.metta` (`207abdc38a59...`), `quality_report.json` (`bf37dcf5e7c5...`) — `13/13` probes passed, `7` cross-perspective pairs.

---

## 4. Representative Domain & Cross-Perspective Probes (`13/13` Passed)

Measured directly on the `2,483,828`-fact full unbounded five-source canonical output (`readiness_full_verified.json`) alongside the `230`-fact offline baseline:

| Domain | Source | Probe ID | Offline Match Count | Full Live Match Count | Status |
| :--- | :--- | :--- | ---: | ---: | :--- |
| **Mathematics** | `openmath` | `mathematics_openmath_group_operation` | `3` | `1` | **PASS** |
| **Mathematics** | `openmath` | `mathematics_openmath_operation_signature` | `3` | `1` | **PASS** |
| **Mathematics** | `openmath` | `mathematics_openmath_group_predicate` | `2` | `3` | **PASS** |
| **Mathematics** | `openmath` | `mathematics_openmath_group_axiom` | `5` | `5` | **PASS** |
| **Biology** | `gene_ontology` | `biology_go_atp_process` (`GO:0015986`) | `1` | `1` | **PASS** |
| **Biology** | `gene_ontology` | `biology_go_membrane_structural_property` | `1` | `1` | **PASS** |
| **Biology** | `gene_ontology` | `biology_go_cross_perspective_membrane` | `5` | `33,770` | **PASS** |
| **Chemistry** | `chebi` | `chemistry_chebi_phenol_taxonomy` | `1` | `1` | **PASS** |
| **Chemistry** | `chebi` | `chemistry_chebi_phenol_chemical_state` | `1` | `1` | **PASS** |
| **Commonsense** | `wordnet` | `commonsense_wordnet_computer_taxonomic` | `3` | `1` | **PASS** |
| **Commonsense** | `wordnet` | `commonsense_wordnet_computer_meronym` | `4` | `10` | **PASS** |
| **Commonsense** | `wordnet` | `commonsense_wordnet_generated_world_bounded` | `11` | `239,237` | **PASS** |
| **Commonsense** | `conceptnet` | `commonsense_conceptnet_predicate` | `7` | `120,142` | **PASS** |

### Cross-Perspective & Predicate Distribution (`2,483,828`-Fact Snapshot)

Measured in `quality_report.json` (`cross_perspective_count: 38,092` out of `1,061,671` `scoped_property_holds_in` records; `24` distinct predicate heads, `predicate_heads_truncated: false`):
- `behavioral_process->spatial_context`: `23,974`
- `functional_use->spatial_context`: `10,041`
- `structural_composition->spatial_context`: `4,077`
- ConceptNet full unbounded added `120,142` `has_predicate` (`capable_of: 22,677`, `causes: 16,801`, `used_for: 39,790`, `at_location: 27,797`, `part_of: 13,077`), `230,137` `has_sort`, and `8,433` `has_scoped_property` records across `7` perspectives.

---

## 5. Provenance & Reference Integrity Verification

- `StreamingQualityValidator` and `audit_snapshot()` verified `complete_records == 2,483,828`, `missing_or_invalid_records == 0`, `unresolved_references == 0`, `duplicate_conflicts == 0`, and `truth_value_audit` bounds (`strength` in `[0.1, 1.0]`, `confidence` in `[0.55, 1.0]`).
- Note: A standalone `audit_snapshot(run_2, strict=True)` check without `download=True` raised only the 5 expected fixture-vs-production `Stale source artifact` comparisons in `errors[:20]` (`0` manifest, `0` parity/stream, `0` unresolved-reference, and `0` provenance errors across all `2,483,828` records), and Run 2's canonical bytes are SHA-256 identical to Run 1's `PASSED` generation.

---

## 6. Documented Limitations, Bottlenecks & Engineering Notes

1. **PathMap Integration Out of Scope (`Issue #116`)**: Rust/C++ PathMap compilation, FFI queries, and trie benchmarks remain completely isolated under Objective 1 KR 1 (`0` bytes modified under `prototype/pathmap-kb*`).
2. **SQLite Cache Thrashing Bottleneck (`4 MB` Cache vs. `~400 MB` Index)**: Keeping `PRAGMA cache_size = -4096` (`4 MB`) in `quality.py` and `-2048` (`2 MB`) in `sinks.py` enforces strict bounded RAM (`~453–571 MiB`), but causes heavy random disk-page eviction across `2.48M` facts (`~65 min` ingestion + `~34 min` `audit_snapshot` parity per full run = `~3.2` hours across two repeat runs). Raising SQLite cache slightly (e.g., `32–64 MiB`, still $O(1)$ bounded) is recommended as a follow-up performance tuning optimization if faster full-data CI turnaround is desired.
3. **ConceptNet `5.7.0` `34M`-Row Gzip Scan**: Deferring `json.loads` metadata parsing until after language/empty-URI/relation filters sped up unbounded ConceptNet from `716.52s` (for `100k` rows) to **`727.76s` for the entire `34M`-row file (`358,712` facts)**. Scheduled weekly CI ([full_scale_ingestion_readiness.yml](../../../.github/workflows/full_scale_ingestion_readiness.yml)) keeps `schedule` runs bounded (`--conceptnet-limit 25000`) within GitHub's runner limits while full `workflow_dispatch` runs assert `mode == 'full_scale_production'` and `integration_ready is True`.
4. **ChEBI Lite (`chebi_lite.obo`) vs. Full `chebi.obo`**: `chebi_lite.obo` (`55.51 MB`, `1,285,783` facts) omits `relationship:` stanzas (`has_part`, `has_role`) exercised in offline fixtures (`phenol_sub_chebi.obo`) while preserving `is_a` sorts and `chemical_state` worlds.
5. **Gene Ontology Live Label Evolution (`GO:0015986`) & WordNet Sorting**: Live `go.obo` (`releases/2026-07-26`) uses primary name `"proton motive force-driven ATP synthesis"` (synonym `"ATP synthesis coupled proton transport"`), handled cleanly via `DomainProbe.concepts`; [wordnet_adapter.py](../python/ingestion/wordnet_adapter.py) deterministically sorts NLTK `hypernyms`, `part_meronyms`, and `hyponyms` to eliminate `PYTHONHASHSEED` drift across subprocesses.
6. **Concrete Release URLs**: `gene_ontology` and `chebi` now pin concrete `version` and `production_sha256` values; when upstream `current.geneontology.org` or `ftp.ebi.ac.uk` publishes a new release, `benchmarks/pinned_sources.json` must be intentionally bumped and re-verified (`pin_status: MISMATCH` fails closed on unapproved drift).

---

## 7. Final Verdict

With concrete 5-source pins verified (`5/5 MATCHED`), identical unbounded 5-source `Run 1 == Run 2` SHA-256 checksums (`2,483,828` facts/run, `4/4` canonical files identical), `13/13` domain & cross-perspective probes passing (`38,092` cross-perspective pairs), strict `full_scale_production` / `integration_ready` gating enforced, and `kb/generated` preserved for ordinary CLI runs, the `v-predicate/1` extraction pipeline is **READY FOR DOWNSTREAM PATHMAP INTEGRATION**.
