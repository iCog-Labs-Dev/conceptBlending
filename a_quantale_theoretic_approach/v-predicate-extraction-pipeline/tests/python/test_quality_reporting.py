"""Adversarial validation, quality reporting, stale-snapshot audit, and scale tests for Issue #115."""

from __future__ import annotations

import gc
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
from typing import Any
import unittest
from unittest.mock import MagicMock, patch

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
if str(PIPELINE_ROOT / "python") not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT / "python"))

from ingestion.acquisition import ProvenanceType, SourceArtifact
from ingestion.base_adapter import BaseSourceAdapter
from ingestion.chebi_adapter import ChebiAdapter
from ingestion.go_adapter import GeneOntologyAdapter
from ingestion.openmath_adapter import OpenMathAdapter
from ingestion.orchestrator import MultiSourceOrchestrator
from ingestion.quality import (
    _MAX_REPORTED_PREDICATE_HEADS,
    QUALITY_REPORT_VERSION,
    StreamingQualityValidator,
    audit_snapshot,
    record_content_sha256,
)
from ingestion.sinks import JsonlFileSink, MettaFileSink
from v_predicate_contract import (
    CONTRACT_VERSION,
    PERSPECTIVE_ROLES,
    AxiomFact,
    ContractValidationError,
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


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _get_current_rss_mb() -> float:
    """Read current process resident set size (VmRSS) in MB."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return float(line.split()[1]) / 1024.0
    except (OSError, IndexError, ValueError):
        pass
    return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 1024.0


def _make_prov(source: str = "test_src", origin: FactOrigin = FactOrigin.ASSERTED) -> Provenance:
    return Provenance(
        source=source,
        source_record_id="rec_1",
        source_uri="http://example.org/test",
        source_version="1.0",
        license="MIT",
        transformation="test_tx",
        origin=origin,
    )


class _MixedScaleAdapter(BaseSourceAdapter):
    """Deterministic streaming adapter emitting N mixed CASL + PropertyWorld records."""

    source_name = "scale_mock"

    def __init__(self, count: int) -> None:
        self.count = count

    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
        return Path("scale_mock")

    def stream_facts(self, limit: int | None = None):
        total = min(self.count, limit) if limit is not None else self.count
        prov = _make_prov("scale_mock")
        t_casl = TruthValue(0.95, 0.90)
        t_pw = TruthValue(0.85, 0.80)
        for i in range(total):
            mod = i % 4
            if mod == 0:
                ev_id = f"ev_scale_sort_{i}"
                yield SortFact(
                    evidence_id=ev_id,
                    edge_id=ev_id,
                    concept=f"concept_{i}",
                    perspective=Perspective.TAXONOMIC_KIND,
                    sort="entity",
                    truth=t_casl,
                    provenance=prov,
                )
            elif mod == 1:
                ev_id = f"ev_scale_pred_{i}"
                yield PredicateFact(
                    evidence_id=ev_id,
                    edge_id=ev_id,
                    concept=f"concept_{i}",
                    perspective=Perspective.STRUCTURAL_COMPOSITION,
                    predicate=f"(rel_head_{i} concept_{i} entity)",
                    truth=t_casl,
                    provenance=prov,
                )
            elif mod == 2:
                ev_id = f"ev_scale_prop_{i}"
                yield PropertyFact(
                    evidence_id=ev_id,
                    edge_id=ev_id,
                    concept=f"concept_{i}",
                    perspective=Perspective.BEHAVIORAL_PROCESS,
                    property_id=f"prop_scale_{i}",
                    property_name="activity",
                    truth=t_casl,
                    provenance=prov,
                )
            else:
                ev_id = f"ev_scale_pw_{i}"
                yield PropertyWorldFact(
                    evidence_id=ev_id,
                    edge_id=ev_id,
                    property_id=f"prop_scale_{i - 1}",
                    perspective=Perspective.SPATIAL_CONTEXT,
                    world="mitochondrial_inner_membrane",
                    truth=t_pw,
                    provenance=prov,
                )


class _MockHttpResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._offset = 0

    def read(self, size: int = -1) -> bytes:
        if self._offset >= len(self._payload):
            return b""
        if size < 0:
            chunk = self._payload[self._offset :]
            self._offset = len(self._payload)
            return chunk
        chunk = self._payload[self._offset : self._offset + size]
        self._offset += len(chunk)
        return chunk

    def __enter__(self) -> "_MockHttpResponse":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None


class TestQualityReporting(unittest.TestCase):
    def test_quality_report_determinism_and_schema(self) -> None:
        """Runs 5-source ingestion independently and verifies byte-for-byte deterministic quality_report.json."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            dir_a = Path(tmp_dir) / "run_a"
            dir_b = Path(tmp_dir) / "run_b"

            sum_a = MultiSourceOrchestrator().run_ingestion(output_dir=dir_a, generation="gen-a")
            sum_b = MultiSourceOrchestrator().run_ingestion(output_dir=dir_b, generation="gen-b")

            rep_a_path = dir_a / "generations" / "gen-a" / "quality_report.json"
            rep_b_path = dir_b / "generations" / "gen-b" / "quality_report.json"
            self.assertTrue(rep_a_path.is_file())
            self.assertTrue(rep_b_path.is_file())
            self.assertEqual(sum_a.quality_report_path, rep_a_path)
            self.assertEqual(sum_b.quality_report_path, rep_b_path)

            # Bit-for-bit identical across independent runs
            self.assertEqual(_file_sha256(rep_a_path), _file_sha256(rep_b_path))
            self.assertEqual(rep_a_path.read_bytes(), rep_b_path.read_bytes())

            # Registered inside run_manifest.json with matching SHA-256 and byte size
            manifest_a = json.loads((dir_a / "current" / "run_manifest.json").read_text(encoding="utf-8"))
            qr_entries = [e for e in manifest_a["output_files"] if e["filename"] == "quality_report.json"]
            self.assertEqual(len(qr_entries), 1)
            self.assertEqual(qr_entries[0]["sha256"], _file_sha256(rep_a_path))
            self.assertEqual(qr_entries[0]["size_bytes"], rep_a_path.stat().st_size)

            report = json.loads(rep_a_path.read_text(encoding="utf-8"))
            self.assertEqual(report["report_version"], QUALITY_REPORT_VERSION)
            self.assertEqual(report["contract_version"], CONTRACT_VERSION)
            self.assertEqual(report["validation"]["status"], "PASSED")
            self.assertEqual(report["validation"]["error_count"], 0)
            self.assertNotIn("generated_at", report)

            for key in (
                "summary",
                "provenance_coverage",
                "origin_coverage",
                "perspective_distribution",
                "cross_perspective_mappings",
                "relation_coverage",
                "casl_elements",
                "property_world_mappings",
                "truth_value_audit",
                "adapters",
                "source_lineage",
                "stale_snapshot_checks",
            ):
                self.assertIn(key, report)

            self.assertEqual(report["summary"]["accepted_facts"], 230)
            self.assertEqual(report["summary"]["rejected_facts"], 0)
            self.assertEqual(report["summary"]["duplicates_deduplicated"], 0)
            self.assertEqual(report["summary"]["duplicate_conflicts"], 0)
            self.assertEqual(report["summary"]["unresolved_references"], 0)
            self.assertEqual(report["summary"]["stale_sources_count"], 0)
            self.assertEqual(manifest_a["quality_summary"], report["summary"])
            self.assertEqual(sum_a.quality_summary, report["summary"])

            # Verify zero wall-clock timestamps leaked into source_lineage
            for src_meta in report["source_lineage"].values():
                self.assertNotIn("retrieval_time", src_meta)

    def test_content_aware_dedup_and_conflict_rejection(self) -> None:
        """Exact identical duplicates deduplicate cleanly; conflicting same-ID payloads raise ContractValidationError."""
        prov = _make_prov("dedup_src")
        f_orig = SortFact(
            evidence_id="ev_dup_1",
            edge_id="ev_dup_1",
            concept="phone",
            perspective=Perspective.TAXONOMIC_KIND,
            sort="device",
            truth=TruthValue(0.95, 0.90),
            provenance=prov,
        )
        f_identical = SortFact(
            evidence_id="ev_dup_1",
            edge_id="ev_dup_1",
            concept="phone",
            perspective=Perspective.TAXONOMIC_KIND,
            sort="device",
            truth=TruthValue(0.95, 0.90),
            provenance=prov,
        )
        f_conflict = SortFact(
            evidence_id="ev_dup_1",
            edge_id="ev_dup_1",
            concept="phone",
            perspective=Perspective.TAXONOMIC_KIND,
            sort="artifact",  # differs!
            truth=TruthValue(0.95, 0.90),
            provenance=prov,
        )
        self.assertEqual(record_content_sha256(f_orig), record_content_sha256(f_identical))
        self.assertNotEqual(record_content_sha256(f_orig), record_content_sha256(f_conflict))

        # 1. Standalone validator strict_unique=True rejects identical duplicate
        with StreamingQualityValidator(strict_unique=True) as strict_val:
            self.assertTrue(strict_val.validate_record(f_orig))
            with self.assertRaisesRegex(ContractValidationError, "duplicate evidence_id"):
                strict_val.validate_record(f_identical)

        # 2. Orchestrator deduplicates identical duplicates cleanly
        class _IdenticalDupAdapter(BaseSourceAdapter):
            source_name = "dedup_src"

            def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                return Path("dedup")

            def stream_facts(self, limit: int | None = None):
                yield f_orig
                yield f_identical

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "dedup_ok"
            summary = MultiSourceOrchestrator(adapters=[_IdenticalDupAdapter()]).run_ingestion(
                output_dir=out_dir,
                generation="dedup-gen",
            )
            self.assertEqual(summary.total_jsonl_facts, 1)
            self.assertEqual(summary.total_casl_facts, 1)
            self.assertEqual(summary.quality_summary["accepted_facts"], 1)
            self.assertEqual(summary.quality_summary["duplicates_deduplicated"], 1)
            self.assertEqual(summary.quality_summary["duplicate_conflicts"], 0)

            jsonl_lines = [
                ln for ln in (out_dir / "current" / "canonical_records.jsonl").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(len(jsonl_lines), 1)
            metta_lines = [
                ln
                for ln in (out_dir / "current" / "V_CASL_Facts.metta").read_text(encoding="utf-8").splitlines()
                if ln.strip() and not ln.strip().startswith(";")
            ]
            self.assertEqual(len(metta_lines), 2)  # primary + provenance

            # 3. Conflicting duplicate aborts and leaves prior current intact
            class _ConflictDupAdapter(BaseSourceAdapter):
                source_name = "dedup_src"

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return Path("conflict")

                def stream_facts(self, limit: int | None = None):
                    yield f_orig
                    yield f_conflict

            with self.assertRaisesRegex(ContractValidationError, "conflicting duplicate evidence_id"):
                MultiSourceOrchestrator(adapters=[_ConflictDupAdapter()]).run_ingestion(
                    output_dir=out_dir,
                    generation="conflict-gen",
                )
            self.assertEqual(os.readlink(out_dir / "current"), os.path.join("generations", "dedup-gen"))
            self.assertFalse((out_dir / "generations" / "conflict-gen").exists())
            self.assertEqual(list(out_dir.glob(".work-*")), [])

    def test_invalid_provenance_truth_and_malformed_blocked(self) -> None:
        """Blocks missing provenance, invalid origin, out-of-range/NaN truth, unbalanced exprs, and bad refs."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "bad_records"
            MultiSourceOrchestrator(adapters=[_MixedScaleAdapter(count=3)]).run_ingestion(
                output_dir=out_dir,
                generation="good-base",
            )
            base_link = os.readlink(out_dir / "current")

            def _make_bad_provenance_license():
                f = SortFact("ev_bad_1", TruthValue(0.9, 0.9), _make_prov(), "ev_bad_1", "a", Perspective.TAXONOMIC_KIND, "b")
                object.__setattr__(f.provenance, "license", "   ")
                return f

            def _make_bad_origin():
                f = SortFact("ev_bad_2", TruthValue(0.9, 0.9), _make_prov(), "ev_bad_2", "a", Perspective.TAXONOMIC_KIND, "b")
                object.__setattr__(f.provenance, "origin", "hallucinated_origin")
                return f

            def _make_out_of_range_truth():
                f = SortFact("ev_bad_3", TruthValue(0.9, 0.9), _make_prov(), "ev_bad_3", "a", Perspective.TAXONOMIC_KIND, "b")
                object.__setattr__(f.truth, "strength", 1.5)
                return f

            def _make_nan_truth():
                f = SortFact("ev_bad_4", TruthValue(0.9, 0.9), _make_prov(), "ev_bad_4", "a", Perspective.TAXONOMIC_KIND, "b")
                object.__setattr__(f.truth, "confidence", math.nan)
                return f

            def _make_unbalanced_predicate():
                f = PredicateFact("ev_bad_5", TruthValue(0.9, 0.9), _make_prov(), "ev_bad_5", "a", Perspective.STRUCTURAL_COMPOSITION, "(part_of a b)")
                object.__setattr__(f, "predicate", "(part_of a b")
                return f

            def _make_generated_world_as_asserted():
                prov_heur = Provenance(
                    source="wordnet",
                    source_record_id="r1",
                    source_uri="http://example.org",
                    source_version="3.0",
                    license="WordNet-3.0",
                    transformation="wordnet_heuristic_world_projection",
                    origin=FactOrigin.ASSERTED,
                )
                return [
                    PropertyFact("ev_p1", TruthValue(0.85, 0.8), _make_prov("wordnet"), "ev_p1", "phone", Perspective.FUNCTIONAL_USE, "prop_1", "call"),
                    PropertyWorldFact("ev_w1", TruthValue(0.70, 0.65), prov_heur, "ev_w1", "prop_1", Perspective.FUNCTIONAL_USE, "phone_world"),
                ]

            def _make_conflicting_property():
                return [
                    PropertyFact("ev_cp1", TruthValue(0.9, 0.9), _make_prov(), "ev_cp1", "phone", Perspective.FUNCTIONAL_USE, "prop_shared", "call"),
                    PropertyFact("ev_cp2", TruthValue(0.9, 0.9), _make_prov(), "ev_cp2", "phone", Perspective.BEHAVIORAL_PROCESS, "prop_shared", "ring"),
                ]

            def _make_dangling_pw():
                return [
                    PropertyWorldFact("ev_dpw", TruthValue(0.9, 0.9), _make_prov(), "ev_dpw", "prop_missing", Perspective.FUNCTIONAL_USE, "w1")
                ]

            cases = [
                ("missing_license", lambda: [_make_bad_provenance_license()]),
                ("invalid_origin", lambda: [_make_bad_origin()]),
                ("truth_gt_1", lambda: [_make_out_of_range_truth()]),
                ("truth_nan", lambda: [_make_nan_truth()]),
                ("unbalanced_pred", lambda: [_make_unbalanced_predicate()]),
                ("generated_world_asserted", _make_generated_world_as_asserted),
                ("conflicting_property", _make_conflicting_property),
                ("dangling_property_world", _make_dangling_pw),
            ]

            for label, factory in cases:
                src_override = "wordnet" if label == "generated_world_asserted" else "test_src"

                class _FaultyAdapter(BaseSourceAdapter):
                    source_name = src_override

                    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                        return Path(label)

                    def stream_facts(self, limit: int | None = None):
                        yield from factory()

                with self.subTest(case=label):
                    with self.assertRaises(ContractValidationError):
                        MultiSourceOrchestrator(adapters=[_FaultyAdapter()]).run_ingestion(
                            output_dir=out_dir,
                            generation=f"bad-{label}",
                        )
                    self.assertEqual(os.readlink(out_dir / "current"), base_link)
                    self.assertFalse((out_dir / "generations" / f"bad-{label}").exists())
                    self.assertEqual(list(out_dir.glob(".work-*")), [])

    def test_source_lineage_binding_blocks_spoofing_live_and_audit(self) -> None:
        """Blocks adapter-to-provenance spoofing in live ingestion and undeclared sources in offline audit."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "lineage_test"
            MultiSourceOrchestrator(adapters=[_MixedScaleAdapter(count=4)]).run_ingestion(
                output_dir=out_dir,
                generation="clean-base",
            )
            base_link = os.readlink(out_dir / "current")

            # 1. Live spoofing: adapter declares source_name='wordnet' but emits 'gene_ontology' or unknown source
            for spoofed_src in ("gene_ontology", "completely_unknown_source"):
                class _SpoofedAdapter(BaseSourceAdapter):
                    source_name = "wordnet"

                    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                        return Path("spoof")

                    def stream_facts(self, limit: int | None = None):
                        yield SortFact(
                            evidence_id="ev_spoof_live_1",
                            edge_id="ev_spoof_live_1",
                            concept="entity",
                            perspective=Perspective.TAXONOMIC_KIND,
                            sort="thing",
                            truth=TruthValue(0.95, 0.90),
                            provenance=_make_prov(spoofed_src),
                        )

                with self.subTest(live_spoof=spoofed_src):
                    with self.assertRaisesRegex(
                        ContractValidationError,
                        "does not match active ingestion source",
                    ):
                        MultiSourceOrchestrator(adapters=[_SpoofedAdapter()]).run_ingestion(
                            output_dir=out_dir,
                            generation=f"spoof-{spoofed_src}",
                        )
                    self.assertEqual(os.readlink(out_dir / "current"), base_link)
                    self.assertFalse((out_dir / "generations" / f"spoof-{spoofed_src}").exists())
                    self.assertEqual(list(out_dir.glob(".work-*")), [])

            # 2. Offline audit: canonical_records.jsonl / V_CASL_Facts.metta record with undeclared source
            gen_dir = out_dir / "generations" / "clean-base"
            jsonl_path = gen_dir / "canonical_records.jsonl"
            casl_path = gen_dir / "V_CASL_Facts.metta"
            manifest_path = gen_dir / "run_manifest.json"
            orig_jsonl = jsonl_path.read_text(encoding="utf-8")
            orig_casl = casl_path.read_text(encoding="utf-8")
            orig_manifest = manifest_path.read_text(encoding="utf-8")

            rogue_record = {
                "evidence_id": "ev_rogue_offline_1",
                "kind": "sort",
                "edge_id": "ev_rogue_offline_1",
                "concept": "rogue_concept",
                "perspective": "taxonomic_kind",
                "sort": "entity",
                "truth": {"strength": 0.9, "confidence": 0.9},
                "provenance": {
                    "source": "rogue_undeclared_source",
                    "source_record_id": "rogue_1",
                    "source_uri": "http://example.org/rogue",
                    "source_version": "1.0",
                    "license": "MIT",
                    "transformation": "rogue_tx",
                    "origin": "asserted",
                },
            }
            jsonl_path.write_text(
                orig_jsonl + json.dumps(rogue_record, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            casl_path.write_text(
                orig_casl
                + "(: ev_rogue_offline_1 (≞ (has_sort ev_rogue_offline_1 rogue_concept taxonomic_kind entity) (stv 0.900 0.900)))\n"
                + "(: ev_rogue_offline_1_provenance (≞ (evidence_provenance ev_rogue_offline_1 rogue_undeclared_source rogue_1 http://example.org/rogue 1.0 MIT rogue_tx asserted) (stv 1.000 1.000)))\n",
                encoding="utf-8",
            )
            # Re-sign manifest file entries (except manifest['sources']) to isolate lineage check
            manifest_obj = json.loads(orig_manifest)
            for entry in manifest_obj["output_files"]:
                fpath = gen_dir / entry["filename"]
                entry["size_bytes"] = fpath.stat().st_size
                entry["sha256"] = _file_sha256(fpath)
            manifest_path.write_text(json.dumps(manifest_obj, indent=2), encoding="utf-8")

            rogue_report = audit_snapshot(gen_dir, strict=False)
            self.assertEqual(rogue_report["validation"]["status"], "FAILED")
            self.assertGreaterEqual(rogue_report["summary"]["rejected_facts"], 2)
            self.assertTrue(
                any("absent from declared source lineage" in err for err in rogue_report["validation"]["errors"]),
                f"Expected lineage error in {rogue_report['validation']['errors']}",
            )
            with self.assertRaisesRegex(ContractValidationError, "absent from declared source lineage"):
                audit_snapshot(gen_dir, strict=True)

            # 3. Verify evidence_id legitimately ending in '_provenance' passes parity & audit cleanly
            jsonl_path.write_text(orig_jsonl, encoding="utf-8")
            casl_path.write_text(orig_casl, encoding="utf-8")
            manifest_path.write_text(orig_manifest, encoding="utf-8")

            class _ProvenanceSuffixAdapter(BaseSourceAdapter):
                source_name = "suffix_src"

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return Path("suffix")

                def stream_facts(self, limit: int | None = None):
                    yield SortFact(
                        evidence_id="ev_legit_provenance",
                        edge_id="ev_legit_provenance",
                        concept="entity",
                        perspective=Perspective.TAXONOMIC_KIND,
                        sort="thing",
                        truth=TruthValue(0.95, 0.90),
                        provenance=_make_prov("suffix_src"),
                    )

            suffix_dir = Path(tmp_dir) / "suffix_ok"
            MultiSourceOrchestrator(adapters=[_ProvenanceSuffixAdapter()]).run_ingestion(
                output_dir=suffix_dir,
                generation="suffix-gen",
            )
            suffix_report = audit_snapshot(suffix_dir, strict=True)
            self.assertEqual(suffix_report["parity_checks"]["jsonl_only_count"], 0)
            self.assertEqual(suffix_report["parity_checks"]["metta_only_count"], 0)

    def test_stale_snapshot_and_corrupt_audit_detection(self) -> None:
        """Detects stale source checksums/versions, JSONL/MeTTa parity drift, corrupt manifests, and unbalanced MeTTa."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "audit_snap"
            orchestrator = MultiSourceOrchestrator()
            orchestrator.run_ingestion(output_dir=out_dir, generation="snap-1")

            # 1. Valid snapshot passes strict audit with matching expected_artifacts
            expected = {
                orchestrator._resolve_source_token(a): a.fetch_artifact(download=False)
                for a in orchestrator.adapters
            }
            valid_report = audit_snapshot(out_dir, expected_artifacts=expected, strict=True)
            self.assertEqual(valid_report["validation"]["status"], "PASSED")
            self.assertFalse(valid_report["stale_snapshot_checks"]["stale_snapshot_detected"])
            self.assertEqual(valid_report["parity_checks"]["jsonl_only_count"], 0)
            self.assertEqual(valid_report["parity_checks"]["metta_only_count"], 0)

            # 2. Stale source artifact detection
            stale_expected = dict(expected)
            stale_expected["wordnet"] = SourceArtifact(
                local_path=expected["wordnet"].local_path,
                source_uri=expected["wordnet"].source_uri,
                source_version="3.1-updated",
                license=expected["wordnet"].license,
                retrieval_time=expected["wordnet"].retrieval_time,
                byte_size=expected["wordnet"].byte_size,
                sha256_checksum="f" * 64,
                provenance_type=ProvenanceType.DOWNLOADED,
            )
            stale_report = audit_snapshot(out_dir, expected_artifacts=stale_expected, strict=False)
            self.assertEqual(stale_report["validation"]["status"], "FAILED")
            self.assertTrue(stale_report["stale_snapshot_checks"]["stale_snapshot_detected"])
            self.assertEqual(stale_report["summary"]["stale_sources_count"], 1)
            self.assertEqual(stale_report["stale_snapshot_checks"]["stale_sources"][0]["source"], "wordnet")
            with self.assertRaises(ContractValidationError):
                audit_snapshot(out_dir, expected_artifacts=stale_expected, strict=True)

            # 3. Corrupt JSONL + missing MeTTa line parity drift
            gen_dir = out_dir / "generations" / "snap-1"
            casl_path = gen_dir / "V_CASL_Facts.metta"
            original_casl = casl_path.read_text(encoding="utf-8")
            casl_lines = original_casl.splitlines()
            # Drop the first primary CASL fact line (keep header + rest)
            casl_path.write_text("\n".join([casl_lines[0]] + casl_lines[2:]) + "\n", encoding="utf-8")

            parity_report = audit_snapshot(gen_dir, strict=False)
            self.assertEqual(parity_report["validation"]["status"], "FAILED")
            self.assertGreater(parity_report["parity_checks"]["jsonl_only_count"], 0)
            self.assertGreater(len(parity_report["parity_checks"]["manifest_errors"]), 0)
            with self.assertRaises(ContractValidationError):
                audit_snapshot(gen_dir, strict=True)

            # 4. Unbalanced MeTTa line detection
            casl_path.write_text(original_casl + "(: broken_id (≞ (has_sort broken_id c taxonomic_kind s) (stv 1.0 1.0))\n", encoding="utf-8")
            unbal_report = audit_snapshot(gen_dir, strict=False)
            self.assertGreater(unbal_report["parity_checks"]["malformed_metta_lines"], 0)
            with self.assertRaises(ContractValidationError):
                audit_snapshot(gen_dir, strict=True)

            # 5. Malformed JSONL line detection
            casl_path.write_text(original_casl, encoding="utf-8")
            jsonl_path = gen_dir / "canonical_records.jsonl"
            jsonl_path.write_text(jsonl_path.read_text(encoding="utf-8") + "{not-valid-json\n", encoding="utf-8")
            bad_jsonl_report = audit_snapshot(gen_dir, strict=False)
            self.assertGreater(bad_jsonl_report["parity_checks"]["malformed_jsonl_lines"], 0)
            self.assertGreater(bad_jsonl_report["summary"]["rejected_facts"], 0)
            with self.assertRaises(ContractValidationError):
                audit_snapshot(gen_dir, strict=True)

    def test_all_five_adapters_semantic_quality_regressions(self) -> None:
        """Verifies semantic expectations across all 5 adapters plus DOWNLOADED provenance reuse."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "five_sources"
            MultiSourceOrchestrator().run_ingestion(output_dir=out_dir, generation="five-1")

            current = out_dir / "current"
            report = json.loads((current / "quality_report.json").read_text(encoding="utf-8"))
            records = [
                json.loads(line)
                for line in (current / "canonical_records.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]

            self.assertEqual(set(report["adapters"].keys()), {"wordnet", "gene_ontology", "chebi", "openmath", "conceptnet"})
            self.assertGreater(report["cross_perspective_mappings"]["cross_perspective_count"], 0)
            self.assertIn("structural_composition->spatial_context", report["cross_perspective_mappings"]["pairs"])

            # 1. WordNet: phone sort, part_of predicate, and discounted GENERATED worlds
            wn_phone = [r for r in records if r["provenance"]["source"] == "wordnet" and r.get("concept") == "phone"]
            self.assertTrue(any(r["kind"] == "has_sort" and r["perspective"] == "taxonomic_kind" for r in wn_phone))
            self.assertTrue(any(r["kind"] == "has_predicate" and r["perspective"] == "structural_composition" and "part_of" in r["predicate"] for r in wn_phone))
            wn_gen_worlds = [
                r for r in records
                if r["provenance"]["source"] == "wordnet"
                and r["kind"] == "scoped_property_holds_in"
                and r["provenance"]["origin"] == "generated"
            ]
            self.assertGreater(len(wn_gen_worlds), 0)
            self.assertTrue(all(r["truth"]["confidence"] <= 0.80 for r in wn_gen_worlds))

            # 2. Gene Ontology: ATP synthesis + cross-perspective mitochondrial_inner_membrane + no obsolete
            go_recs = [r for r in records if r["provenance"]["source"] == "gene_ontology"]
            self.assertTrue(any(r.get("concept") == "atp_synthesis_coupled_proton_transport" and r.get("sort") == "oxidative_phosphorylation" for r in go_recs))
            self.assertTrue(any(r.get("concept") == "atp_synthesis_coupled_proton_transport" and "part_of" in r.get("predicate", "") for r in go_recs))
            self.assertFalse(any("obsolete" in r.get("concept", "") for r in go_recs))
            mim_prop = next(r for r in go_recs if r["kind"] == "has_scoped_property" and r.get("concept") == "mitochondrial_inner_membrane")
            self.assertEqual(mim_prop["perspective"], "structural_composition")
            self.assertTrue(
                any(
                    r["kind"] == "scoped_property_holds_in"
                    and r["property_id"] == mim_prop["property_id"]
                    and r["perspective"] == "spatial_context"
                    for r in go_recs
                )
            )

            # 3. ChEBI: phenol structure/role/conjugate_acid + chemical_state worlds + no obsolete
            chebi_recs = [r for r in records if r["provenance"]["source"] == "chebi"]
            self.assertFalse(any("obsolete" in r.get("concept", "") for r in chebi_recs))
            self.assertTrue(any(r.get("concept") == "phenol" and "(has_part phenol hydroxyl_group)" == r.get("predicate") for r in chebi_recs))
            self.assertTrue(any(r.get("concept") == "phenol" and "(has_part phenol benzene)" == r.get("predicate") for r in chebi_recs))
            self.assertTrue(any(r.get("concept") == "phenol" and "(has_role phenol antiseptic)" == r.get("predicate") for r in chebi_recs))
            self.assertTrue(any(r.get("concept") == "phenol" and "(is_conjugate_acid_of phenol phenolate)" == r.get("predicate") for r in chebi_recs))
            self.assertTrue(any(r["kind"] == "has_scoped_property" and r.get("concept") == "phenol" and r.get("property_name") == "chemical_state" for r in chebi_recs))

            # 4. OpenMath: operations + arrow signatures + predicates + equational axioms
            om_recs = [r for r in records if r["provenance"]["source"] == "openmath"]
            self.assertTrue(any(r["kind"] == "operation_signature" and r.get("signature") == "(arrow group group group)" for r in om_recs))
            self.assertTrue(any(r["kind"] == "predicate_signature" and r.get("signature") == "(arrow group Boolean)" for r in om_recs))
            self.assertTrue(any(r["kind"] == "has_axiom" and "operation" in r.get("axiom", "") for r in om_recs))

            # 5. ConceptNet: computer/phenol/short_circuit across multiple perspectives
            cn_recs = [r for r in records if r["provenance"]["source"] == "conceptnet"]
            cn_persps = {r["perspective"] for r in cn_recs if "perspective" in r}
            self.assertTrue(
                {
                    "taxonomic_kind",
                    "functional_use",
                    "behavioral_process",
                    "spatial_context",
                    "structural_composition",
                    "descriptive_property",
                    "causal_prerequisite",
                }.issubset(cn_persps)
            )
            self.assertTrue(all(0.0 <= r["truth"]["strength"] <= 1.0 and 0.0 <= r["truth"]["confidence"] <= 1.0 for r in cn_recs))

        # 6. DOWNLOADED provenance reuse fix on go, chebi, openmath
        with tempfile.TemporaryDirectory() as tmp_dir:
            cache_root = Path(tmp_dir) / "dl_cache"
            go_payload = (PIPELINE_ROOT / "fixtures" / "bioenergetics_sub_go.obo").read_bytes()
            chebi_payload = (PIPELINE_ROOT / "fixtures" / "phenol_sub_chebi.obo").read_bytes()
            om_payload = (PIPELINE_ROOT / "fixtures" / "group_theory_sub_openmath.ocd").read_bytes()

            adapters = [
                (GeneOntologyAdapter(cache_dir=cache_root / "go"), go_payload),
                (ChebiAdapter(cache_dir=cache_root / "chebi"), chebi_payload),
                (OpenMathAdapter(cache_dir=cache_root / "openmath"), om_payload),
            ]
            for adapter, payload in adapters:
                with patch("urllib.request.urlopen", return_value=_MockHttpResponse(payload)):
                    art = adapter.fetch_artifact(download=True, force_refresh=True)
                self.assertEqual(art.provenance_type, ProvenanceType.DOWNLOADED)
                facts = list(adapter.stream_facts(limit=2))
                self.assertEqual(len(facts), 2)
                assert adapter.last_artifact is not None
                self.assertEqual(
                    adapter.last_artifact.provenance_type,
                    ProvenanceType.DOWNLOADED,
                    f"{adapter.source_name} stream_facts() overwrote DOWNLOADED provenance!",
                )

    def test_bounded_memory_validation_and_audit_at_scale(self) -> None:
        """Verifies bounded-RAM O(1) working-set RSS across 10k, 30k, and 90k records for live run + audit."""
        scales = (10_000, 30_000, 90_000)
        run_rss: dict[int, float] = {}
        audit_rss: dict[int, float] = {}

        with tempfile.TemporaryDirectory() as tmp_dir:
            for n in scales:
                out_dir = Path(tmp_dir) / f"scale_{n}"
                orch = MultiSourceOrchestrator(adapters=[_MixedScaleAdapter(count=n)])

                gc.collect()
                summary = orch.run_ingestion(output_dir=out_dir, generation=f"gen-{n}")
                self.assertEqual(summary.total_jsonl_facts, n)
                self.assertEqual(summary.quality_summary["accepted_facts"], n)
                run_rss[n] = _get_current_rss_mb()

                report = audit_snapshot(out_dir, strict=True)
                self.assertEqual(report["summary"]["accepted_facts"], n)
                audit_rss[n] = _get_current_rss_mb()

                self.assertLess(run_rss[n], 400.0)
                self.assertLess(audit_rss[n], 400.0)
                if n == 90_000:
                    expected_unique_heads = n // 4
                    self.assertEqual(
                        report["relation_coverage"]["distinct_predicate_heads"],
                        expected_unique_heads,
                    )
                    self.assertEqual(
                        report["relation_coverage"]["predicate_head_limit"],
                        _MAX_REPORTED_PREDICATE_HEADS,
                    )
                    self.assertTrue(report["relation_coverage"]["predicate_heads_truncated"])
                    self.assertEqual(
                        len(report["relation_coverage"]["predicate_heads"]),
                        _MAX_REPORTED_PREDICATE_HEADS,
                    )

        # Verify flat working-set RSS growth from 10k to 90k (9x scale)
        run_delta = run_rss[90_000] - run_rss[10_000]
        audit_delta = audit_rss[90_000] - audit_rss[10_000]
        self.assertLess(run_delta, 10.0, f"Ingestion RSS grew by {run_delta:.2f}MB from 10k to 90k")
        self.assertLess(audit_delta, 10.0, f"Audit RSS grew by {audit_delta:.2f}MB from 10k to 90k")

    def test_validator_and_sinks_contain_no_unbounded_python_containers(self) -> None:
        """Rule 23 & HE-13 introspection guard: no Python attribute scales with distinct FactKind symbols."""
        cycles = 2_000  # 22,000+ high-cardinality facts spanning all 11 FactKind variants
        prov = _make_prov("introspect_src")
        truth = TruthValue(0.95, 0.90)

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
            return 0

        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            val = StreamingQualityValidator(strict_unique=True, allowed_sources={"introspect_src"})
            jsonl_sink = JsonlFileSink(tmp_path / "all.jsonl", deduplicate=True)
            metta_sink = MettaFileSink(tmp_path / "all.metta", deduplicate=True)
            try:
                for i in range(cycles):
                    c = f"concept_{i}"
                    records = [
                        SortFact(f"ev_s_{i}", truth, prov, f"ev_s_{i}", c, Perspective.TAXONOMIC_KIND, f"sort_{i}"),
                        OperationFact(f"ev_op_{i}", truth, prov, f"ev_op_{i}", c, Perspective.INFORMATION_COMPUTATIONAL, f"op_{i}"),
                        OperationSignatureFact(f"ev_ops_{i}", truth, prov, f"ev_op_{i}", f"(arrow {c} {c})"),
                        PredicateFact(f"ev_pr_{i}", truth, prov, f"ev_pr_{i}", c, Perspective.STRUCTURAL_COMPOSITION, f"(rel_head_{i} {c} entity)"),
                        PredicateSignatureFact(f"ev_prs_{i}", truth, prov, f"ev_pr_{i}", f"(arrow {c} Boolean)"),
                        AxiomFact(f"ev_ax_{i}", truth, prov, f"ev_ax_{i}", c, Perspective.INFORMATION_COMPUTATIONAL, f"(eq (op_{i} x) x)"),
                        PropertyFact(f"ev_pf_{i}", truth, prov, f"ev_pf_{i}", c, Perspective.BEHAVIORAL_PROCESS, f"prop_{i}", f"pname_{i}"),
                        PropertyWorldFact(f"ev_pw_{i}", truth, prov, f"ev_pw_{i}", f"prop_{i}", Perspective.SPATIAL_CONTEXT, f"world_{i}"),
                        PerspectiveDefinitionFact(f"ev_pd_{i}", truth, prov, Perspective.TAXONOMIC_KIND, PERSPECTIVE_ROLES[Perspective.TAXONOMIC_KIND]),
                        SubperspectiveFact(f"ev_sp_{i}", truth, prov, Perspective.BEHAVIORAL_PROCESS, Perspective.FUNCTIONAL_USE),
                        PerspectiveMatchFact(f"ev_pm_{i}", truth, prov, Perspective.SPATIAL_CONTEXT, Perspective.TAXONOMIC_KIND, PERSPECTIVE_ROLES[Perspective.TAXONOMIC_KIND]),
                    ]
                    for rec in records:
                        self.assertTrue(val.validate_record(rec, expected_source="introspect_src"))
                        jsonl_sink.write_fact(rec)
                        metta_sink.write_fact(rec)

                jsonl_sink.flush()
                metta_sink.flush()
                val.finalize_validation()
                report = val.build_quality_report()
                self.assertEqual(report["relation_coverage"]["distinct_predicate_heads"], cycles)
                self.assertEqual(len(report["relation_coverage"]["predicate_heads"]), _MAX_REPORTED_PREDICATE_HEADS)
                self.assertTrue(report["relation_coverage"]["predicate_heads_truncated"])

                for component_name, obj in (
                    ("validator", val),
                    ("jsonl_sink", jsonl_sink),
                    ("metta_sink", metta_sink),
                ):
                    max_len = _max_container_len(vars(obj), set())
                    self.assertLessEqual(
                        max_len,
                        _MAX_REPORTED_PREDICATE_HEADS,
                        f"{component_name} retains unbounded Python container of len {max_len} across {cycles * 11} high-cardinality records!",
                    )
            finally:
                jsonl_sink.close()
                metta_sink.close()
                val.close()

    def test_cli_audit_snapshot_flag(self) -> None:
        """Verifies ingest_cli.py --audit-snapshot passes on valid snapshot and fails non-zero on tamper."""
        cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{PIPELINE_ROOT.parents[1]}:{env.get('PYTHONPATH', '')}"

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_audit"
            res_run = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--sources",
                    "all",
                    "--output-dir",
                    str(out_dir),
                    "--limit",
                    "3",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            self.assertEqual(res_run.returncode, 0, f"CLI ingestion failed: {res_run.stderr}")
            self.assertIn("Quality Report:", res_run.stdout)
            self.assertTrue((out_dir / "current" / "quality_report.json").is_file())

            res_audit = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--audit-snapshot",
                    str(out_dir),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            self.assertEqual(res_audit.returncode, 0, f"CLI audit failed: {res_audit.stderr}\n{res_audit.stdout}")
            self.assertIn("PASSED", res_audit.stdout)

            # Corrupt canonical_records.jsonl -> --audit-snapshot must exit non-zero
            jsonl_path = out_dir / "current" / "canonical_records.jsonl"
            jsonl_path.write_text("{corrupt\n", encoding="utf-8")
            res_fail = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--audit-snapshot",
                    str(out_dir),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
            )
            self.assertNotEqual(res_fail.returncode, 0)


if __name__ == "__main__":
    unittest.main()
