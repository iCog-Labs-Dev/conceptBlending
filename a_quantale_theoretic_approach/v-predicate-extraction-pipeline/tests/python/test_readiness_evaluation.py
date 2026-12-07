"""Adversarial readiness evaluation, determinism, pinning, domain, and O(1) memory tests for Issue #116."""

from __future__ import annotations

import gc
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
from typing import Any
import unittest

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PIPELINE_ROOT.parents[1]
if str(PIPELINE_ROOT / "python") not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT / "python"))

from ingestion.acquisition import ProvenanceType, SourceArtifact
from ingestion.base_adapter import BaseSourceAdapter
from ingestion.orchestrator import MultiSourceOrchestrator
from ingestion.readiness import (
    DEFAULT_FIVE_SOURCE_PROBES,
    READINESS_REPORT_VERSION,
    DomainProbe,
    ReadinessEvaluationError,
    evaluate_domain_probes,
    evaluate_readiness,
    load_pinned_sources,
)
from v_predicate_contract import (
    CONTRACT_VERSION,
    PERSPECTIVE_ROLES,
    AxiomFact,
    FactOrigin,
    OperationFact,
    OperationSignatureFact,
    Perspective,
    PerspectiveDefinitionFact,
    PerspectiveMatchFact,
    PredicateFact,
    PredicateSignatureFact,
    PropertyFact,
    PropertyWorldFact,
    Provenance,
    SortFact,
    SubperspectiveFact,
    TruthValue,
)


def _get_current_rss_mb() -> float:
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return float(line.split()[1]) / 1024.0
    except (OSError, IndexError, ValueError):
        pass
    return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 1024.0


def _make_prov(source: str, version: str = "1.0") -> Provenance:
    return Provenance(
        source=source,
        source_record_id="rec_1",
        source_uri="http://example.org/test",
        source_version=version,
        license="MIT",
        transformation="readiness_test_tx",
        origin=FactOrigin.ASSERTED,
    )


class _AllKindsReadinessAdapter(BaseSourceAdapter):
    """Streaming adapter emitting all 11 FactKind variants across high-cardinality concepts."""

    source_name = "hc_readiness"

    def __init__(self, cycles: int) -> None:
        self.cycles = cycles

    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
        return Path("hc_readiness")

    def stream_facts(self, limit: int | None = None):
        max_records = limit if limit is not None else self.cycles * 11
        prov = _make_prov("hc_readiness")
        t_casl = TruthValue(0.95, 0.90)
        t_pw = TruthValue(0.85, 0.80)
        emitted = 0
        for i in range(self.cycles):
            c = f"concept_{i}"
            prop_id = f"prop_hc_{i}"
            records = (
                SortFact(f"ev_s_{i}", t_casl, prov, f"ev_s_{i}", c, Perspective.TAXONOMIC_KIND, f"sort_{i}"),
                OperationFact(f"ev_op_{i}", t_casl, prov, f"ev_op_{i}", c, Perspective.INFORMATION_COMPUTATIONAL, f"op_{i}"),
                OperationSignatureFact(f"ev_ops_{i}", t_casl, prov, f"ev_op_{i}", f"(arrow {c} {c})"),
                PredicateFact(
                    f"ev_pr_{i}",
                    t_casl,
                    prov,
                    f"ev_pr_{i}",
                    c,
                    Perspective.STRUCTURAL_COMPOSITION,
                    f"(rel_head_{i} {c} entity)",
                ),
                PredicateSignatureFact(f"ev_prs_{i}", t_casl, prov, f"ev_pr_{i}", f"(arrow {c} Boolean)"),
                AxiomFact(
                    f"ev_ax_{i}",
                    t_casl,
                    prov,
                    f"ev_ax_{i}",
                    c,
                    Perspective.INFORMATION_COMPUTATIONAL,
                    f"(eq (op_{i} x) x)",
                ),
                PropertyFact(
                    f"ev_pf_{i}",
                    t_casl,
                    prov,
                    f"ev_pf_{i}",
                    c,
                    Perspective.STRUCTURAL_COMPOSITION,
                    prop_id,
                    "activity",
                ),
                PropertyWorldFact(
                    f"ev_pw_{i}",
                    t_pw,
                    prov,
                    f"ev_pw_{i}",
                    prop_id,
                    Perspective.SPATIAL_CONTEXT,
                    "mitochondrial_inner_membrane",
                ),
                PerspectiveDefinitionFact(
                    f"ev_pd_{i}",
                    t_casl,
                    prov,
                    Perspective.TAXONOMIC_KIND,
                    PERSPECTIVE_ROLES[Perspective.TAXONOMIC_KIND],
                ),
                SubperspectiveFact(
                    f"ev_sp_{i}",
                    t_casl,
                    prov,
                    Perspective.BEHAVIORAL_PROCESS,
                    Perspective.FUNCTIONAL_USE,
                ),
                PerspectiveMatchFact(
                    f"ev_pm_{i}",
                    t_casl,
                    prov,
                    Perspective.SPATIAL_CONTEXT,
                    Perspective.TAXONOMIC_KIND,
                    PERSPECTIVE_ROLES[Perspective.TAXONOMIC_KIND],
                ),
            )
            for rec in records:
                if emitted >= max_records:
                    return
                emitted += 1
                yield rec


class TestReadinessEvaluation(unittest.TestCase):
    def test_five_source_readiness_determinism_and_schema(self) -> None:
        """Runs repeated 5-source readiness evaluation offline and verifies determinism, metrics, and manifests."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "readiness_5src"
            report = evaluate_readiness(
                output_dir=out_dir,
                download=False,
                strict=True,
            )

            self.assertEqual(report["report_version"], READINESS_REPORT_VERSION)
            self.assertEqual(report["contract_version"], CONTRACT_VERSION)
            self.assertEqual(report["status"], "PASSED")
            self.assertTrue(report["integration_ready"])
            self.assertEqual(report["mode"], "fixture_baseline")

            # Repeated-run determinism across canonical outputs
            det = report["determinism"]
            self.assertTrue(det["verified"])
            for artifact_name in (
                "canonical_records.jsonl",
                "V_CASL_Facts.metta",
                "V_PropertyWorldKB.metta",
                "quality_report.json",
            ):
                self.assertIn(artifact_name, det["files"])
                entry = det["files"][artifact_name]
                self.assertEqual(len(entry["run_1_sha256"]), 64)
                self.assertEqual(entry["run_1_sha256"], entry["run_2_sha256"])
                self.assertTrue(entry["matches"])

            # Telemetry: timings, peak memory, counts, and byte sizes
            run1 = report["runs"]["run_1"]
            self.assertGreater(run1["elapsed_seconds"], 0.0)
            self.assertGreater(run1["peak_rss_kib"], 0)
            self.assertEqual(run1["summary"]["total_jsonl_facts"], 230)
            self.assertEqual(run1["summary"]["total_casl_facts"], 74)
            self.assertEqual(run1["summary"]["total_property_world_facts"], 156)
            self.assertGreater(run1["output_sizes"]["total_output_bytes"], 0)
            self.assertGreater(run1["output_sizes"]["files"]["canonical_records.jsonl"], 0)

            # Provenance completeness and zero unresolved references
            self.assertEqual(
                run1["quality_summary"]["unresolved_references"],
                0,
            )
            self.assertEqual(
                run1["quality_summary"]["rejected_facts"],
                0,
            )
            self.assertEqual(
                set(report["source_lineage"].keys()),
                {"wordnet", "gene_ontology", "chebi", "openmath", "conceptnet"},
            )
            for src_meta in report["source_lineage"].values():
                self.assertTrue(src_meta["sha256_checksum"])
                self.assertGreater(src_meta["byte_size"], 0)

            self.assertGreater(len(report["limitations"]), 0)
            self.assertTrue((out_dir / "readiness_report.json").is_file())
            self.assertTrue((out_dir / "readiness_report.md").is_file())

    def test_domain_and_cross_perspective_probe_gates(self) -> None:
        """Verifies Math, Biology (cross-perspective), Chemistry, and Commonsense checks pass and missing probes fail."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            full_dir = Path(tmp_dir) / "full_probes"
            report = evaluate_readiness(output_dir=full_dir, download=False, strict=True)
            domain = report["domain_checks"]
            self.assertTrue(domain["all_passed"])
            self.assertEqual(len(domain["checks"]), len(DEFAULT_FIVE_SOURCE_PROBES))
            domains_covered = {chk["domain"] for chk in domain["checks"]}
            self.assertEqual(domains_covered, {"mathematics", "biology", "chemistry", "commonsense"})

            cross_persp = report["runs"]["run_1"]["cross_perspective_mappings"]
            self.assertGreater(cross_persp["cross_perspective_count"], 0)
            self.assertIn("structural_composition->spatial_context", cross_persp["pairs"])

            # Negative: evaluate OpenMath-only output against full 5-source probes -> must fail
            partial_dir = Path(tmp_dir) / "partial_probes"
            partial_report = evaluate_readiness(
                output_dir=partial_dir,
                sources=["openmath"],
                download=False,
                strict=False,
            )
            self.assertEqual(partial_report["status"], "FAILED")
            self.assertFalse(partial_report["integration_ready"])
            self.assertFalse(partial_report["domain_checks"]["all_passed"])
            failed_ids = {
                chk["probe_id"]
                for chk in partial_report["domain_checks"]["checks"]
                if not chk["passed"]
            }
            self.assertTrue(any("biology" in pid or "go" in pid for pid in failed_ids))
            self.assertTrue(any("chemistry" in pid or "chebi" in pid for pid in failed_ids))
            with self.assertRaises(ReadinessEvaluationError):
                evaluate_readiness(
                    output_dir=Path(tmp_dir) / "partial_strict",
                    sources=["openmath"],
                    download=False,
                    strict=True,
                )

    def test_determinism_drift_and_fixture_fallback_fail_closed(self) -> None:
        """Blocks silent fixture fallback on download=True (HE-01) and non-deterministic repeat runs (HE-04)."""
        # 1. Fixture fallback under download=True must fail closed
        class _FakeFixtureFallbackAdapter(BaseSourceAdapter):
            source_name = "wordnet"

            def fetch_artifact(
                self,
                download: bool = False,
                cache_dir: Path | None = None,
                force_refresh: bool = False,
            ) -> SourceArtifact:
                art = SourceArtifact(
                    local_path=PIPELINE_ROOT / "fixtures" / "wordnet_sub.json",
                    source_uri="bundled://wordnet_offline",
                    source_version="3.0",
                    license="WordNet-3.0",
                    retrieval_time="2026-01-01T00:00:00Z",
                    byte_size=1302,
                    sha256_checksum="a" * 64,
                    provenance_type=ProvenanceType.FIXTURE,
                )
                self.last_artifact = art
                return art

            def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                return self.fetch_artifact(download=download, cache_dir=cache_dir).local_path

            def stream_facts(self, limit: int | None = None):
                yield SortFact(
                    evidence_id="ev_wn_fb_1",
                    edge_id="ev_wn_fb_1",
                    concept="computer",
                    perspective=Perspective.TAXONOMIC_KIND,
                    sort="machine",
                    truth=TruthValue(0.95, 0.90),
                    provenance=_make_prov("wordnet", "3.0"),
                )

        with tempfile.TemporaryDirectory() as tmp_dir:
            fb_dir = Path(tmp_dir) / "fixture_fallback"
            fb_orch = MultiSourceOrchestrator(adapters=[_FakeFixtureFallbackAdapter()])
            fb_report = evaluate_readiness(
                output_dir=fb_dir,
                orchestrator=fb_orch,
                download=True,
                probes=(),
                strict=False,
            )
            self.assertEqual(fb_report["status"], "FAILED")
            self.assertTrue(
                any("fixture" in msg.lower() for msg in fb_report["failures"]),
                f"Expected fixture provenance error in {fb_report['failures']}",
            )
            with self.assertRaises(ReadinessEvaluationError):
                evaluate_readiness(
                    output_dir=Path(tmp_dir) / "fixture_fallback_strict",
                    orchestrator=MultiSourceOrchestrator(adapters=[_FakeFixtureFallbackAdapter()]),
                    download=True,
                    probes=(),
                    strict=True,
                )

            # 2. Non-deterministic output between Run 1 and Run 2 must fail closed
            class _DriftAdapter(BaseSourceAdapter):
                source_name = "drift_src"

                def __init__(self) -> None:
                    self.calls = 0

                def fetch_artifact(
                    self,
                    download: bool = False,
                    cache_dir: Path | None = None,
                    force_refresh: bool = False,
                ) -> SourceArtifact:
                    art = SourceArtifact(
                        local_path=PIPELINE_ROOT / "fixtures" / "wordnet_sub.json",
                        source_uri="bundled://drift",
                        source_version="1.0",
                        license="MIT",
                        retrieval_time="2026-01-01T00:00:00Z",
                        byte_size=100,
                        sha256_checksum="b" * 64,
                        provenance_type=ProvenanceType.CACHED,
                    )
                    self.last_artifact = art
                    return art

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return self.fetch_artifact().local_path

                def stream_facts(self, limit: int | None = None):
                    self.calls += 1
                    sort_target = "alpha" if self.calls == 1 else "beta"
                    yield SortFact(
                        evidence_id=f"ev_drift_{self.calls}",
                        edge_id=f"ev_drift_{self.calls}",
                        concept="drift_item",
                        perspective=Perspective.TAXONOMIC_KIND,
                        sort=sort_target,
                        truth=TruthValue(0.95, 0.90),
                        provenance=_make_prov("drift_src"),
                    )

            drift_dir = Path(tmp_dir) / "drift_eval"
            drift_report = evaluate_readiness(
                output_dir=drift_dir,
                orchestrator=MultiSourceOrchestrator(adapters=[_DriftAdapter()]),
                download=False,
                probes=(),
                strict=False,
            )
            self.assertEqual(drift_report["status"], "FAILED")
            self.assertFalse(drift_report["determinism"]["verified"])
            with self.assertRaises(ReadinessEvaluationError):
                evaluate_readiness(
                    output_dir=Path(tmp_dir) / "drift_strict",
                    orchestrator=MultiSourceOrchestrator(adapters=[_DriftAdapter()]),
                    download=False,
                    probes=(),
                    strict=True,
                )

            # 3. Cold-cache DOWNLOADED -> warm-cache CACHED transition with identical facts passes determinism
            class _CacheTransitionAdapter(BaseSourceAdapter):
                source_name = "gene_ontology"

                def __init__(self) -> None:
                    self.calls = 0

                def fetch_artifact(
                    self,
                    download: bool = False,
                    cache_dir: Path | None = None,
                    force_refresh: bool = False,
                ) -> SourceArtifact:
                    self.calls += 1
                    ptype = ProvenanceType.DOWNLOADED if self.calls == 1 else ProvenanceType.CACHED
                    art = SourceArtifact(
                        local_path=PIPELINE_ROOT / "fixtures" / "bioenergetics_sub_go.obo",
                        source_uri="http://current.geneontology.org/ontology/go.obo",
                        source_version="releases/2026-07-26",
                        license="CC-BY-4.0",
                        retrieval_time="2026-01-01T00:00:00Z",
                        byte_size=2266,
                        sha256_checksum="a" * 64,
                        provenance_type=ptype,
                    )
                    self.last_artifact = art
                    return art

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return self.fetch_artifact().local_path

                def stream_facts(self, limit: int | None = None):
                    prov = Provenance(
                        source="gene_ontology",
                        source_record_id="GO:0015986_prop",
                        source_uri="http://current.geneontology.org/ontology/go.obo",
                        source_version="releases/2026-07-26",
                        license="CC-BY-4.0",
                        transformation="go_adapter_v1",
                        origin=FactOrigin.ASSERTED,
                    )
                    t = TruthValue(0.9, 0.9)
                    yield PropertyFact(
                        evidence_id="ev_go_live_rename_1",
                        edge_id="ev_go_live_rename_1",
                        concept="proton_motive_force_driven_atp_synthesis",
                        perspective=Perspective.STRUCTURAL_COMPOSITION,
                        property_id="prop_go_live_rename_1",
                        property_name="proton_motive_force_driven_atp_synthesis",
                        truth=t,
                        provenance=prov,
                    )
                    yield PropertyWorldFact(
                        evidence_id="ev_go_live_rename_w1",
                        edge_id="ev_go_live_rename_w1",
                        property_id="prop_go_live_rename_1",
                        perspective=Perspective.SPATIAL_CONTEXT,
                        world="mitochondrial_inner_membrane",
                        truth=t,
                        provenance=prov,
                    )

            go_live_probes = tuple(
                p
                for p in DEFAULT_FIVE_SOURCE_PROBES
                if p.probe_id in {"biology_go_atp_process", "biology_go_cross_perspective_membrane"}
            )
            trans_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "cache_transition",
                orchestrator=MultiSourceOrchestrator(adapters=[_CacheTransitionAdapter()]),
                download=True,
                verify_pins=False,
                probes=go_live_probes,
                strict=True,
            )
            self.assertEqual(trans_report["status"], "PASSED")
            self.assertTrue(trans_report["determinism"]["verified"])
            self.assertTrue(
                trans_report["determinism"]["files"]["quality_report.json"].get("cache_transition_normalized")
            )

            # 4. Python API alias normalization (e.g., sources=["go"] -> "gene_ontology")
            go_alias_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "go_alias",
                sources=["go"],
                download=False,
                probes=tuple(p for p in DEFAULT_FIVE_SOURCE_PROBES if p.source == "gene_ontology"),
                strict=True,
            )
            self.assertEqual(go_alias_report["status"], "PASSED")
            self.assertEqual(list(go_alias_report["source_lineage"].keys()), ["gene_ontology"])

    def test_pinned_snapshot_verification_and_mismatch_fail(self) -> None:
        """Loads benchmarks/pinned_sources.json and rejects hash/version/URI/license/missing-source failures (HE-04)."""
        pins_path = PIPELINE_ROOT / "benchmarks" / "pinned_sources.json"
        self.assertTrue(pins_path.is_file(), f"Missing pinned snapshot config: {pins_path}")
        pins = load_pinned_sources(pins_path)
        self.assertEqual(
            set(pins.keys()),
            {"wordnet", "gene_ontology", "chebi", "openmath", "conceptnet"},
        )
        self.assertEqual(
            pins["wordnet"]["production_sha256"],
            "cbda5ea6eef7f36a97a43d4a75f85e07fccbb4f23657d27b4ccbc93e2646ab59",
        )

        with tempfile.TemporaryDirectory() as tmp_dir:
            # 1. Fixture SHA-256 mismatch fails
            bad_sha_pins = {k: dict(v) for k, v in pins.items()}
            bad_sha_pins["openmath"]["fixture_sha256"] = "0" * 64
            bad_sha_file = Path(tmp_dir) / "bad_sha_pins.json"
            bad_sha_file.write_text(json.dumps({"sources": bad_sha_pins}, indent=2), encoding="utf-8")

            bad_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "bad_pin_eval",
                pins_file=bad_sha_file,
                verify_pins=True,
                download=False,
                strict=False,
            )
            self.assertEqual(bad_report["status"], "FAILED")
            self.assertTrue(bad_report["pin_verification"]["pin_mismatch_detected"])
            with self.assertRaises(ReadinessEvaluationError):
                evaluate_readiness(
                    output_dir=Path(tmp_dir) / "bad_pin_strict",
                    pins_file=bad_sha_file,
                    verify_pins=True,
                    download=False,
                    strict=True,
                )

            # 2. Pinned non-rolling version mismatch fails
            bad_ver_pins = {k: dict(v) for k, v in pins.items()}
            bad_ver_pins["wordnet"]["version"] = "9.9.9"
            bad_ver_file = Path(tmp_dir) / "bad_ver_pins.json"
            bad_ver_file.write_text(json.dumps({"sources": bad_ver_pins}, indent=2), encoding="utf-8")
            ver_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "bad_ver_eval",
                pins_file=bad_ver_file,
                verify_pins=True,
                download=False,
                limit_per_source=15,
                probes=(),
                strict=False,
            )
            self.assertEqual(ver_report["status"], "FAILED")
            self.assertTrue(any("version mismatch" in msg.lower() for msg in ver_report["failures"]))

            # 3. Pinned URI mismatch fails
            bad_uri_pins = {k: dict(v) for k, v in pins.items()}
            bad_uri_pins["openmath"]["source_uri"] = "https://example.invalid/wrong.ocd"
            bad_uri_file = Path(tmp_dir) / "bad_uri_pins.json"
            bad_uri_file.write_text(json.dumps({"sources": bad_uri_pins}, indent=2), encoding="utf-8")
            uri_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "bad_uri_eval",
                pins_file=bad_uri_file,
                verify_pins=True,
                download=False,
                limit_per_source=15,
                probes=(),
                strict=False,
            )
            self.assertEqual(uri_report["status"], "FAILED")
            self.assertTrue(any("uri mismatch" in msg.lower() for msg in uri_report["failures"]))

            # 4. Missing required pin key fails closed
            missing_pin_map = {k: dict(v) for k, v in pins.items() if k != "chebi"}
            missing_pin_file = Path(tmp_dir) / "missing_pin.json"
            missing_pin_file.write_text(json.dumps({"sources": missing_pin_map}, indent=2), encoding="utf-8")
            miss_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "missing_pin_eval",
                pins_file=missing_pin_file,
                verify_pins=True,
                download=False,
                limit_per_source=15,
                probes=(),
                strict=False,
            )
            self.assertEqual(miss_report["status"], "FAILED")
            self.assertTrue(any("missing from pinned_sources" in msg.lower() for msg in miss_report["failures"]))

            # 5. HE-15 / 0-fact source injection inside evaluate_readiness fails closed
            class _EmptySourceAdapter(BaseSourceAdapter):
                source_name = "empty_src"

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return Path("empty_src")

                def stream_facts(self, limit: int | None = None):
                    if False:
                        yield None

            empty_report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "empty_src_eval",
                orchestrator=MultiSourceOrchestrator(adapters=[_EmptySourceAdapter()]),
                download=False,
                verify_pins=False,
                probes=(),
                strict=False,
            )
            self.assertEqual(empty_report["status"], "FAILED")
            self.assertTrue(any("0 accepted facts" in msg.lower() or "empty" in msg.lower() for msg in empty_report["failures"]))

            class _SpoofingSourceAdapter(BaseSourceAdapter):
                source_name = "wordnet"

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return Path("wordnet")

                def stream_facts(self, limit: int | None = None):
                    yield SortFact(
                        evidence_id="ev_spoof_readiness_1",
                        edge_id="ev_spoof_readiness_1",
                        concept="computer",
                        perspective=Perspective.TAXONOMIC_KIND,
                        sort="machine",
                        truth=TruthValue(0.95, 0.90),
                        provenance=_make_prov("chebi"),
                    )

            with self.assertRaises(Exception):
                evaluate_readiness(
                    output_dir=Path(tmp_dir) / "spoof_eval",
                    orchestrator=MultiSourceOrchestrator(adapters=[_SpoofingSourceAdapter()]),
                    download=False,
                    verify_pins=False,
                    probes=(),
                    strict=True,
                )

    def test_cross_perspective_join_and_corrupt_jsonl_fail_closed(self) -> None:
        """Joined structural<->spatial cross-perspective check rejects non-joined GO terms and corrupt JSONL."""

        class _UnjoinedGoAdapter(BaseSourceAdapter):
            source_name = "gene_ontology"

            def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                return Path("gene_ontology")

            def stream_facts(self, limit: int | None = None):
                prov = _make_prov("gene_ontology", "releases/2026-07-26")
                t = TruthValue(0.95, 0.90)
                # Satisfy individual property/world probes without joining structural_composition -> spatial_context
                yield PropertyFact(
                    evidence_id="ev_go_sc_unjoined",
                    edge_id="ev_go_sc_unjoined",
                    concept="mitochondrial_inner_membrane",
                    perspective=Perspective.STRUCTURAL_COMPOSITION,
                    property_id="prop_struct_unlinked",
                    property_name="cellular_location",
                    truth=t,
                    provenance=prov,
                )
                yield PropertyFact(
                    evidence_id="ev_go_sp_base",
                    edge_id="ev_go_sp_base",
                    concept="mitochondrial_inner_membrane",
                    perspective=Perspective.SPATIAL_CONTEXT,
                    property_id="prop_same_persp_spatial",
                    property_name="cellular_location",
                    truth=t,
                    provenance=prov,
                )
                yield PropertyWorldFact(
                    evidence_id="ev_go_sp_only",
                    edge_id="ev_go_sp_only",
                    property_id="prop_same_persp_spatial",
                    perspective=Perspective.SPATIAL_CONTEXT,
                    world="mitochondrial_inner_membrane",
                    truth=t,
                    provenance=prov,
                )

        with tempfile.TemporaryDirectory() as tmp_dir:
            go_probes = tuple(p for p in DEFAULT_FIVE_SOURCE_PROBES if p.source == "gene_ontology")
            report = evaluate_readiness(
                output_dir=Path(tmp_dir) / "unjoined_go",
                orchestrator=MultiSourceOrchestrator(adapters=[_UnjoinedGoAdapter()]),
                download=False,
                verify_pins=False,
                probes=go_probes,
                strict=False,
            )
            self.assertEqual(report["status"], "FAILED")
            self.assertTrue(any("cross-perspective" in msg.lower() for msg in report["failures"]))

            bad_jsonl = Path(tmp_dir) / "corrupt.jsonl"
            bad_jsonl.write_text('{"valid": true}\nnot-json\n', encoding="utf-8")
            with self.assertRaises(ReadinessEvaluationError):
                evaluate_domain_probes(bad_jsonl)

    def test_readiness_evaluator_o1_memory_introspection(self) -> None:
        """Rule 23.3 & HE-13: streaming readiness across all 11 FactKinds keeps O(1) RSS and containers."""

        def _max_container_len(value: Any, seen: set[int]) -> int:
            obj_id = id(value)
            if obj_id in seen:
                return 0
            if isinstance(value, (dict, list, set, frozenset)):
                seen.add(obj_id)
                best = len(value)
                items = value.values() if isinstance(value, dict) else value
                for item in items:
                    best = max(best, _max_container_len(item, seen))
                return best
            if isinstance(value, tuple):
                seen.add(obj_id)
                best = len(value)
                for item in value:
                    best = max(best, _max_container_len(item, seen))
                return best
            if hasattr(value, "__dict__"):
                seen.add(obj_id)
                return _max_container_len(vars(value), seen)
            return 0

        probe = DomainProbe(
            probe_id="hc_pred_probe",
            domain="mathematics",
            source="hc_readiness",
            concept="concept_1",
            kind="has_predicate",
            predicate_prefix="(rel_head_1 ",
        )
        rss_points: dict[int, float] = {}
        with tempfile.TemporaryDirectory() as tmp_dir:
            for cycles in (500, 2_000):
                expected_facts = cycles * 11
                out_dir = Path(tmp_dir) / f"hc_{expected_facts}"
                orch = MultiSourceOrchestrator(adapters=[_AllKindsReadinessAdapter(cycles=cycles)])
                gc.collect()
                report = evaluate_readiness(
                    output_dir=out_dir,
                    orchestrator=orch,
                    download=False,
                    probes=(probe,),
                    verify_pins=False,
                    strict=True,
                )
                rss_points[expected_facts] = _get_current_rss_mb()
                self.assertEqual(report["status"], "PASSED")
                self.assertLess(rss_points[expected_facts], 400.0)
                self.assertEqual(report["runs"]["run_1"]["summary"]["total_jsonl_facts"], expected_facts)
                self.assertGreater(
                    report["runs"]["run_1"]["cross_perspective_mappings"].get("cross_perspective_count", 0),
                    0,
                )

                jsonl_path = out_dir / "run_1" / "current" / "canonical_records.jsonl"
                domain_res = evaluate_domain_probes(jsonl_path, probes=(probe,))
                self.assertTrue(domain_res["all_passed"])

                for obj_name, obj in (
                    ("orchestrator", orch),
                    ("probe", probe),
                    ("domain_res", domain_res),
                    ("report", report),
                ):
                    max_len = _max_container_len(
                        vars(obj) if hasattr(obj, "__dict__") else obj,
                        set(),
                    )
                    self.assertLessEqual(
                        max_len,
                        256,
                        f"{obj_name} retains unbounded container of len {max_len} across {expected_facts} records",
                    )

            rss_delta = rss_points[22_000] - rss_points[5_500]
            self.assertLess(rss_delta, 15.0, f"Readiness RSS grew by {rss_delta:.2f}MB across 4x all-11-kinds scale")

    def test_cli_evaluate_readiness_and_workflow_config(self) -> None:
        """Verifies CLI --evaluate-readiness flags, error exits, and manual/scheduled full-data workflow separation."""
        cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{REPO_ROOT}:{env.get('PYTHONPATH', '')}"

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_readiness"
            cache_dir = Path(tmp_dir) / "cli_cache"
            res = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--evaluate-readiness",
                    "--sources",
                    "all",
                    "--limit",
                    "40",
                    "--conceptnet-limit",
                    "10",
                    "--cache-dir",
                    str(cache_dir),
                    "--no-verify-pins",
                    "--pins-file",
                    str(PIPELINE_ROOT / "benchmarks" / "pinned_sources.json"),
                    "--output-dir",
                    str(out_dir),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            self.assertEqual(res.returncode, 0, f"CLI readiness failed:\n{res.stderr}\n{res.stdout}")
            self.assertIn("Readiness Status:       PASSED", res.stdout)
            self.assertIn("Determinism Verified:   True", res.stdout)
            self.assertIn("Readiness Report:", res.stdout)
            self.assertTrue((out_dir / "readiness_report.json").is_file())
            self.assertTrue((out_dir / "readiness_report.md").is_file())
            payload = json.loads((out_dir / "readiness_report.json").read_text(encoding="utf-8"))
            self.assertFalse(payload["pin_verification"]["enabled"])

            # Mutually incompatible CLI flags and failing pins must exit non-zero
            for bad_args in (
                ["--evaluate-readiness", "--dry-run", "--output-dir", str(out_dir)],
                ["--evaluate-readiness", "--format", "metta", "--output-dir", str(out_dir)],
                ["--evaluate-readiness", "--audit-snapshot", "--output-dir", str(out_dir)],
            ):
                bad_res = subprocess.run(
                    [sys.executable, str(cli_path), *bad_args],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                )
                self.assertNotEqual(bad_res.returncode, 0, f"Expected non-zero exit for {bad_args}")

            bad_pins = load_pinned_sources(PIPELINE_ROOT / "benchmarks" / "pinned_sources.json")
            bad_pins["openmath"]["fixture_sha256"] = "0" * 64
            bad_pins_file = Path(tmp_dir) / "cli_bad_pins.json"
            bad_pins_file.write_text(json.dumps({"sources": bad_pins}), encoding="utf-8")
            fail_pin_res = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--evaluate-readiness",
                    "--pins-file",
                    str(bad_pins_file),
                    "--output-dir",
                    str(Path(tmp_dir) / "cli_bad_pin_out"),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            self.assertNotEqual(fail_pin_res.returncode, 0)

        full_wf = REPO_ROOT / ".github" / "workflows" / "full_scale_ingestion_readiness.yml"
        self.assertTrue(full_wf.is_file(), f"Missing full-data workflow: {full_wf}")
        wf_text = full_wf.read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch:", wf_text)
        self.assertIn("schedule:", wf_text)
        self.assertIn("--evaluate-readiness", wf_text)
        self.assertIn("--download", wf_text)
        self.assertIn("upload-artifact", wf_text)
        self.assertNotIn("torch", wf_text.lower())

        sample_ci = REPO_ROOT / ".github" / "workflows" / "ci_cd_pipeline.yml"
        sample_text = sample_ci.read_text(encoding="utf-8")
        self.assertIn("test_readiness_evaluation.py", sample_text)
        smoke_section = sample_text.split("Run Multi-Source Ingestion Pipeline Smoke Test", 1)[1]
        self.assertNotIn("--download", smoke_section)


if __name__ == "__main__":
    unittest.main()
