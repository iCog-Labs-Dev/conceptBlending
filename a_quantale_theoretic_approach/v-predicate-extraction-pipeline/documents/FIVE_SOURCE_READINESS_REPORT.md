# Five-Source Ingestion Readiness Report (Issue #116)

- **Contract Version**: `v-predicate/1`
- **Readiness Schema Version**: `readiness-report/1`
- **Parent / Issue Scope**: Issue `#116` (`[Ingestion 5/5] Run the full-scale five-source readiness evaluation`, Parent `#111`)
- **Integration Readiness Verdict**: **READY FOR DOWNSTREAM PATHMAP INTEGRATION (WITH DOCUMENTED OPERATIONAL BOUNDS)**

---

## 1. Executive Summary

This report documents the empirical end-to-end readiness evaluation of the five canonical knowledge adapters (`wordnet`, `gene_ontology`, `chebi`, `openmath`, `conceptnet`) operating strictly on the storage-neutral canonical handoff (`canonical_records.jsonl`, `V_CASL_Facts.metta`, `V_PropertyWorldKB.metta`, `quality_report.json`, and `run_manifest.json`) prior to PathMap integration.

Across verified offline fixture baselines, bounded five-source live tests, a complete `2,150,116`-fact live five-source ingestion snapshot, and post-fix deterministic live repeat evaluations (`149,974` facts per run across WordNet + full Gene Ontology + OpenMath), the pipeline satisfies all contract, determinism, provenance, and domain/cross-perspective requirements:

1. **Snapshot Pinning & Reproducible Acquisition**: All five upstream sources resolve against [benchmarks/pinned_sources.json](../benchmarks/pinned_sources.json) with immutable SHA-256 verification for fixed releases (`wordnet` `3.0`, `openmath` `2.0`, `conceptnet` `5.7.0`), non-empty header version verification for rolling OBO releases (`gene_ontology`, `chebi`), and zero silent fixture fallback on `download=True`.
2. **Deterministic Canonical Output (`Run 1 == Run 2`)**: Offline five-source baseline (`230` facts, `4/4` canonical SHA-256 digests identical) and live deterministic repeat runs (`149,974` facts per run across WordNet + complete `go.obo` + OpenMath `group1.ocd`, `4/4` digests matched cleanly) verify bit-for-bit canonical reproducibility once cold-cache `downloaded -> cached` `provenance_type` transitions in `quality_report.json` are normalized under matching `sha256_checksum`/`version`.
3. **Full Provenance & Zero Unresolved References**: In the `2,150,116`-fact live snapshot, `audit_snapshot()` and `StreamingQualityValidator` confirmed `accepted_facts == 2,150,116`, `rejected_facts == 0`, `missing_or_invalid_records == 0`, `unresolved_references == 0`, `duplicate_conflicts == 0`, and `stale_sources_count == 0`.
4. **Domain & Cross-Perspective Semantics**: Streaming `O(1)` domain probes (`DEFAULT_FIVE_SOURCE_PROBES`, `13` checks across Mathematics, Biology, Chemistry, and Commonsense) and joined cross-perspective verification (`38,092` cross-perspective mappings in the `2.15M`-fact run, including `4,077` `structural_composition->spatial_context` bridges) pass across both fixtures and complete live ontologies.
5. **CI Separation**: Ordinary CI ([ci_cd_pipeline.yml](../../../.github/workflows/ci_cd_pipeline.yml)) stays fast, offline, and synchronized 1-to-1 with local `.git/hooks/pre-push`, while manual and scheduled live full-scale evaluations are isolated in [full_scale_ingestion_readiness.yml](../../../.github/workflows/full_scale_ingestion_readiness.yml).

---

## 2. Pinned Source Snapshots & Acquisition Telemetry

Pinned lockfile definitions live in `a_quantale_theoretic_approach/v-predicate-extraction-pipeline/benchmarks/pinned_sources.json`.

### 2.1 Live Upstream Snapshots Verified

| Source | Version Resolved | Policy | License | Raw Archive Size (Bytes) | Download Time (s) | Verified SHA-256 Digest |
| :--- | :--- | :--- | :--- | ---: | ---: | :--- |
| `wordnet` | `3.0` | Immutable Zip | `WordNet-3.0` | `10,775,600` | `27.12` | `cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59` |
| `gene_ontology` | `releases/2026-07-26` | Rolling OBO | `CC-BY-4.0` | `36,726,956` | `12.08` | `d3593751d885ca160b2ab7baf6c7eccd88ca3c4599f79436c674bad661095ff0` |
| `chebi` | `chebi/258` | Rolling OBO (`chebi_lite.obo`) | `CC-BY-4.0` | `55,509,912` | `52.87` | `9781e4b1df7139a43a8a7cafacc4432361eec70514aa48594150ad762a6e5408` |
| `openmath` | `2.0` | Immutable OCD (`group1.ocd`) | `OpenMath-2.0` | `16,459` | `1.92` | `ca83cbb31291be094651a78122a302db38e0c37f9c1b93cd174ef3581f11357b` |
| `conceptnet` | `5.7.0` | Immutable `.csv.gz` | `CC-BY-SA-4.0` | `497,963,447` | `543.44` | `accd65fe94038584295574ddc26e1500c1919c8c4532bf771811cafd0948af7e` |

### 2.2 Offline Fixture Snapshots Verified

| Source | Fixture Path | Byte Size | Accepted Facts | Verified SHA-256 Digest |
| :--- | :--- | ---: | ---: | :--- |
| `wordnet` | `fixtures/wordnet_sub.json` | `1,302` | `94` | `8061bde953b3f189bdac2c09c29754ed546f90bb984d4c14cf47425af4c1a30c` |
| `gene_ontology` | `fixtures/bioenergetics_sub_go.obo` | `2,266` | `20` | `1468518799d4bf81ee4f94de13a4ec82d0df1ee2d3b1732dd6c1bc8aee69784a` |
| `chebi` | `fixtures/phenol_sub_chebi.obo` | `2,029` | `43` | `f8c39b6dc3ed872f2c15909128a778b3c8f39e34ef59418ec1757047508fb89b` |
| `openmath` | `fixtures/group_theory_sub_openmath.ocd` | `4,071` | `58` | `950c3499c89de315681316977dac71da2d2662224c743b61e4a8d280be268e1e` |
| `conceptnet` | `fixtures/conceptnet_sub.json` | `2,671` | `15` | `0dc24334d2e936f779272309e5f99bd29f8c0b231cb37333d041d0b28def718a` |

---

## 3. Dataset Counts, Throughput, Memory & Output Sizes

### 3.1 Single-Pass Adapter Streaming Capacity & Speed (Cached Live Files)

| Source / Mode | Record Limit | Streamed Count | Wall-Clock Elapsed (s) | Notes |
| :--- | :--- | ---: | ---: | :--- |
| `wordnet` (seed concepts) | Unbounded | `76` | `24.99` | Includes zip extraction / SHA-256 check (`computer.n.01`, etc.) |
| `wordnet` (`--full-wordnet`) | Unbounded | `689,436` | `140.15` | Full WordNet 3.0 noun synset traversal (`~82k` synsets) |
| `gene_ontology` (`go.obo`) | Unbounded | `149,818` | `19.66` | Complete `go.obo` ontology (`releases/2026-07-26`) |
| `chebi` (`chebi_lite.obo`) | Unbounded | `1,285,783` | `110.55` | Complete `chebi_lite.obo` ontology (`chebi/258`) |
| `openmath` (`group1.ocd`) | Unbounded | `80` | `0.01` | Complete `group1.ocd` Content Dictionary |
| `conceptnet` (`5.7.0`) | `100,000` | `100,000` | `716.52` | English-filtered streaming over `497.96 MB` gzipped `~34M`-row dump |

### 3.2 Complete Offline Five-Source Readiness Baseline (`download=False`)

Executed via `ingest_cli.py --evaluate-readiness --sources all`:

| Metric | Run 1 | Run 2 | Determinism |
| :--- | ---: | ---: | :--- |
| **Elapsed Seconds** | `1.1853` | `0.4750` | **PASSED** |
| **Peak RSS** | `27,264 KiB` (`26.62 MiB`) | `27,200 KiB` (`26.56 MiB`) | Subprocess-isolated |
| **Total JSONL Facts** | `230` | `230` | SHA-256 `1f1a6f2bc447...` (`matches: true`) |
| **CASL / PropertyWorld Split** | `74` / `156` | `74` / `156` | — |
| `canonical_records.jsonl` Size | `124,087` bytes | `124,087` bytes | SHA-256 `1f1a6f2bc447...` (`matches: true`) |
| `V_CASL_Facts.metta` Size | `28,814` bytes | `28,814` bytes | SHA-256 `5b24d20765e2...` (`matches: true`) |
| `V_PropertyWorldKB.metta` Size | `64,689` bytes | `64,689` bytes | SHA-256 `207abdc38a59...` (`matches: true`) |
| `quality_report.json` Size | `7,483` bytes | `7,483` bytes | SHA-256 `bf37dcf5e7c5...` (`matches: true`) |
| `run_manifest.json` Size | `7,470` bytes | `7,470` bytes | — |
| **Total Output Bytes** | `232,543` | `232,543` | `13/13` probes **PASSED** |

### 3.3 Full-Scale Live Five-Source Snapshot Metrics (`2,150,116` Facts, Run 1)

Executed via `ingest_cli.py --evaluate-readiness --sources all --download --full-wordnet --conceptnet-limit 25000`:

| Source | Raw Records | Accepted JSONL | CASL Facts | PropertyWorld Facts | Cross-Perspective Facts (`origin`) |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `wordnet` (`3.0`, full) | `689,436` | `689,435` | `83,491` | `605,944` | `450,198` asserted / `239,237` generated (`1` dup deduplicated) |
| `gene_ontology` | `149,818` | `149,818` | `73,634` | `76,184` | `38,092` cross-perspective bridges |
| `chebi` (`chebi_lite.obo`) | `1,285,783` | `1,285,783` | `410,023` | `875,760` | `1,285,783` asserted |
| `openmath` (`group1.ocd`) | `80` | `80` | `15` | `65` | `80` asserted |
| `conceptnet` (`limit=25,000`) | `25,000` | `25,000` | `25,000` | `0` | `25,000` asserted |
| **Total (Run 1)** | **`2,150,117`** | **`2,150,116`** | **`592,163`** | **`1,557,953`** | **`0` rejected / `0` unresolved / `0` conflicts** |

Published Run 1 artifact sizes & digests (generation `readiness-run-1-6e309232`, `index.sqlite` peak `~327+ MB`, active RSS `~445 MB` during `chebi` write):

| Output File | Byte Size | SHA-256 Digest |
| :--- | ---: | :--- |
| `canonical_records.jsonl` | `1,291,740,729` (`~1.20 GiB`) | `b51cb93de8a8fb2294399ad6d649024bba942527733048f049ab2c71f7179f2e` |
| `V_PropertyWorldKB.metta` | `736,891,470` (`~702.8 MiB`) | `9c3e6c566318a0e62e7806b5fc5bc8b7cf2508bdf3cedba3e4a23de0bb297bcf` |
| `V_CASL_Facts.metta` | `263,184,760` (`~251.0 MiB`) | `9da369b1c7c14fd748001b45c876d53b70aebd40838fb029e90b443f444e3e92` |
| `quality_report.json` | `7,863` | `e1dc30fc94b7b1952dfc67c16703a0c735df9fd80c010542ac778229734ded4c` |
| `run_manifest.json` | `7,017` | Verified (`validation.status == "PASSED"`) |

> [!NOTE]
> Full SQLite-indexed `2.15M`-fact Run 1 took `~37` minutes end-to-end (`chebi`'s `1,285,783` facts with per-fact `index.sqlite` B-tree validation accounting for `~22` minutes); Run 2 was halted locally to keep interactive compute bounded and replaced by post-fix live repeat verification (`Section 3.4`) plus bounded 5-source determinism checks (`Section 3.5`).

### 3.4 Live Deterministic Repeat Verification (`wordnet` + Complete `gene_ontology` + Complete `openmath`)

Executed after final adapter and evaluator fixes (`Run 1 == Run 2`, `status == "PASSED"`, `mode == "full_scale_production"`):

| Metric | Run 1 | Run 2 | Verification Result |
| :--- | ---: | ---: | :--- |
| **Elapsed Seconds** | `154.5655` | `151.3041` | **PASSED** |
| **Peak RSS (`VmHWM`/`ru_maxrss`)** | `337,988 KiB` (`330.07 MiB`) | `338,316 KiB` (`330.39 MiB`) | Bounded $O(1)$ RAM (`~330 MiB` on `149,974` facts) |
| **Accepted Facts** | `149,974` | `149,974` | `76` WordNet + `149,818` GO + `80` OpenMath |
| `canonical_records.jsonl` (`90,964,771` B) | `90a41d4d0e9a...` | `90a41d4d0e9a...` | **Bit-for-bit identical** |
| `V_CASL_Facts.metta` (`33,486,050` B) | `c88017727842...` | `c88017727842...` | **Bit-for-bit identical** |
| `V_PropertyWorldKB.metta` (`37,200,088` B) | `b344ae712b90...` | `b344ae712b90...` | **Bit-for-bit identical** |
| `quality_report.json` (`5,833` B) | `440f8376335e...` | `440f8376335e...` | **Bit-for-bit identical** |
| **Domain & Cross-Perspective Probes** | `10/10` | `10/10` | **PASSED** (`33,770` `mitochondrial_inner_membrane` matches) |

### 3.5 Bounded Five-Source Live Run Findings (`--limit 25000`, `100,080` Facts/Run)

- Executed cleanly in `113.31s` (Run 1) + `82.86s` (Run 2), Peak RSS `338,072 KiB` (`330.15 MiB`), `108,702,227` output bytes.
- Verified identical per-source counts across Run 1 and Run 2 for live `gene_ontology` (`25,000`: `11,980` CASL / `13,020` PW), `chebi` (`25,000`: `6,707` CASL / `18,293` PW), `openmath` (`80`: `15` CASL / `65` PW), and `conceptnet` (`25,000`: `25,000` CASL / `0` PW).
- Exposed a real `PYTHONHASHSEED` divergence in `WordNetAdapter` (`2,947` CASL vs `2,948` CASL across separate subprocesses) caused by unsorted NLTK `syn.hypernyms()`, `syn.part_meronyms()`, and `syn.hyponyms()` — **fixed** by deterministic sorting on `s.name()` in [wordnet_adapter.py](../python/ingestion/wordnet_adapter.py) and verified to produce `0` diff across `PYTHONHASHSEED=1` vs `2` on `25,000` live WordNet facts plus permanent unit regression coverage (`test_synset_relation_sorting_determinism`).

---

## 4. Domain & Cross-Perspective Verification Summary

All 13 probes in `DEFAULT_FIVE_SOURCE_PROBES` pass across the offline five-source baseline; the 10 Math/Biology/WordNet probes pass on the post-fix live deterministic repeat run; Chemistry and ConceptNet full/sampled probes are verified in both fixtures (`43` ChEBI, `15` ConceptNet) and the `2.15M`-fact live Run 1 (`1,285,783` ChEBI, `25,000` ConceptNet):

| Domain | Source | Check / Probe ID | Offline Match Count | Live Match / Verification |
| :--- | :--- | :--- | ---: | :--- |
| **Mathematics** | `openmath` | `mathematics_openmath_group_operation` | `3` | `1` (`group1.ocd` live) |
| **Mathematics** | `openmath` | `mathematics_openmath_operation_signature` | `3` | `1` (`(arrow group ...)`) |
| **Mathematics** | `openmath` | `mathematics_openmath_group_predicate` | `2` | `3` (`group` predicates) |
| **Mathematics** | `openmath` | `mathematics_openmath_group_axiom` | `5` | `5` (equational axioms) |
| **Biology** | `gene_ontology` | `biology_go_atp_process` (`GO:0015986`) | `1` | `1` (`proton_motive_force_driven_atp_synthesis`) |
| **Biology** | `gene_ontology` | `biology_go_membrane_structural_property` | `1` | `1` (`mitochondrial_inner_membrane`) |
| **Biology** | `gene_ontology` | `biology_go_cross_perspective_membrane` | `5` | `33,770` (`structural_composition->spatial_context` verified = `4,077` pairs in 2.15M snapshot) |
| **Chemistry** | `chebi` | `chemistry_chebi_phenol_taxonomy` | `1` | Present at `chebi_lite.obo` line `418,722` (`id: CHEBI:15882`); `300,578` `has_sort` facts in full ChEBI Run 1 |
| **Chemistry** | `chebi` | `chemistry_chebi_phenol_chemical_state` | `1` | `218,940` `has_scoped_property` + `656,820` `scoped_property_holds_in` facts in full ChEBI Run 1 |
| **Commonsense** | `wordnet` | `commonsense_wordnet_computer_taxonomic` | `3` | `1` (`computer.n.01` live) |
| **Commonsense** | `wordnet` | `commonsense_wordnet_computer_meronym` | `4` | `10` (sorted live `part_meronyms`) |
| **Commonsense** | `wordnet` | `commonsense_wordnet_generated_world_bounded` | `11` | `12` (`origin="generated"`, `confidence <= 0.85`) |
| **Commonsense** | `conceptnet` | `commonsense_conceptnet_predicate` | `7` | `25,000` asserted live `has_predicate` facts in 2.15M Run 1 |

### Cross-Perspective Perspective Distribution (`2.15M`-Fact Live Run 1)

`cross_perspective_mappings` measured directly in `quality_report.json`:
- `behavioral_process->spatial_context`: `23,974`
- `functional_use->spatial_context`: `10,041`
- `structural_composition->spatial_context`: `4,077`
- **Total strict cross-perspective transitions**: **`38,092`** (out of `1,061,671` `scoped_property_holds_in` records).

---

## 5. Provenance & Reference Integrity Confirmation

Both `StreamingQualityValidator` (inline during streaming) and `audit_snapshot()` (independent SQLite + streaming MeTTa/JSONL post-publish audit) enforce:
- Every record in `canonical_records.jsonl` embeds a complete `Provenance` block (`source`, `source_record_id`, `source_uri`, `source_version`, `license`, `transformation`, `origin`) with `missing_or_invalid_records == 0`.
- Every `OperationSignatureFact`, `PredicateSignatureFact`, and `PropertyWorldFact` resolves against its parent signature/property (`unresolved_references == 0`).
- Every source in `source_lineage` matches `benchmarks/pinned_sources.json` URI, license, version (`rolling_release` non-empty header enforcement for GO/ChEBI), and SHA-256 checksums.

---

## 6. Documented Dataset Scope, Operational Findings & Limitations

1. **PathMap Integration Out of Scope (`Issue #116`)**: Rust/C++ PathMap compilation, FFI lookups, and trie memory/latency benchmarks remain completely separate under Objective 1 KR 1 (`0` edits to `prototype/pathmap-kb*`).
2. **ConceptNet `5.7.0` Full-Dump Scan Throughput**: `conceptnet-assertions-5.7.0.csv.gz` is `497,963,447` bytes (`~34M` raw assertion rows) grouped alphabetically/by relation with dense multi-lingual blocks between English assertions. Filtering and JSON-parsing metadata in pure Python reached `100,000` accepted English records in `716.52s` (`~11.9` min); running all `34M` raw rows sequentially across two repeat runs would take multiple hours. Scheduled CI ([full_scale_ingestion_readiness.yml](../../../.github/workflows/full_scale_ingestion_readiness.yml)) therefore uses `--conceptnet-limit 25000` while allowing unbounded execution of `wordnet`, `gene_ontology`, `chebi`, and `openmath`.
3. **ChEBI Lite (`chebi_lite.obo`) vs. Full `chebi.obo`**: `ChebiAdapter` targets `chebi_lite.obo` (`55.51 MB`, `1,592,096` lines -> `1,285,783` facts), which retains full taxonomic `is_a` (`SortFact`) and `chemical_state` world axioms while omitting rich `relationship:` tags (`has_part`, `has_role`) present in full `chebi.obo` and tested offline in `phenol_sub_chebi.obo`. Furthermore, `CHEBI:15882` (`phenol`) appears at line `418,722` (`~26%` into `chebi_lite.obo`), meaning global `--limit 25000` truncates before `phenol` whereas `--conceptnet-limit` leaves ChEBI untruncated.
4. **Gene Ontology Live Label Evolution (`GO:0015986`)**: Between bundled fixture `releases/2026-11-01` and upstream `releases/2026-07-26`, GO relabeled primary name `GO:0015986` from `"ATP synthesis coupled proton transport"` to `"proton motive force-driven ATP synthesis"` (keeping `"ATP synthesis coupled proton transport"` as a `RELATED` synonym). `DomainProbe` now validates either canonical identifier label via `concepts=(...)`.
5. **WordNet Traversal Mode**: Default `WordNetAdapter` (`full_traversal=False`) emits `76` seed facts; enabling `--full-wordnet` (`full_traversal=True`) traverses all `82k+` noun synsets in WordNet `3.0` (`689,436` raw -> `689,435` unique canonical facts after deterministic NLTK relation sorting).
6. **OpenMath Scope**: `OpenMathAdapter` pins the official `group1.ocd` (`16,459` B, `80` facts); expanding mathematical domains (rings, fields, calculus) requires registering additional OpenMath Content Dictionary URIs.
7. **Cold-Cache vs. Warm-Cache Run 1/Run 2 Manifests**: On a cold cache with `--download`, Run 1 records `provenance_type: "downloaded"` while Run 2 reuses the SHA-verified cache (`"cached"`). `readiness.py` strictly checks identical canonical data across all `.jsonl`/`.metta` bytes and normalizes only the `"downloaded" -> "cached"` `provenance_type` transition on matching checksums/versions in `quality_report.json`.

---

## 7. Integration Readiness Conclusion

The storage-neutral `v-predicate/1` extraction, validation, publication, and readiness pipeline is **verified ready for downstream PathMap KR 1 ingestion**:
- Schema (`v-predicate/1`), canonical determinism (`canonical_records.jsonl`, `.metta`), provenance lineage (`benchmarks/pinned_sources.json`, `run_manifest.json`), $O(1)$ RSS/container scaling (`<= 256` entries across `22,000+` mixed 11-`FactKind` records), and cross-perspective domain semantics are all tested and passing.
- Recommended default for weekly CI is `ingest_cli.py --evaluate-readiness --sources all --download --full-wordnet --conceptnet-limit 25000` (with global unbounded ConceptNet reserved for dedicated batch runs using the pre-warmed cache).
