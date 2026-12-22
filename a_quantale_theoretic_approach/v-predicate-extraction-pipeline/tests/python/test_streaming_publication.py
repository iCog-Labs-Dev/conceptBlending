"""Adversarial regression test suite for atomic versioned generation publication,
disk-backed bounded-RAM streaming, and v-predicate/1 contract integrity.
"""

from __future__ import annotations

import gc
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import tracemalloc
import unittest
from unittest.mock import patch

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
if str(PIPELINE_ROOT / "python") not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT / "python"))

from ingestion.base_adapter import BaseSourceAdapter
from ingestion.orchestrator import MultiSourceOrchestrator, StreamingRecordValidator
from ingestion.sinks import DiskKeySet, JsonlFileSink, MettaFileSink
from v_predicate_contract import (
    CONTRACT_VERSION,
    ContractValidationError,
    FactOrigin,
    Perspective,
    PropertyFact,
    PropertyWorldFact,
    Provenance,
    SortFact,
    TruthValue,
)


def _get_process_rss_mb() -> float:
    """Read actual resident set size (RSS) in megabytes from /proc/self/status or resource."""
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    return float(line.split()[1]) / 1024.0
                if line.startswith("VmRSS:"):
                    return float(line.split()[1]) / 1024.0
    except (OSError, IndexError, ValueError):
        pass
    try:
        import psutil  # type: ignore[import-not-found]

        return float(psutil.Process().memory_info().rss) / (1024.0 * 1024.0)
    except Exception:
        pass
    return float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) / 1024.0


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _dir_digests(directory: Path) -> dict[str, str]:
    digests: dict[str, str] = {}
    for item in sorted(directory.iterdir()):
        if item.is_file():
            digests[item.name] = _file_sha256(item)
    return digests


class MockLargeStreamAdapter(BaseSourceAdapter):
    source_name = "mock_large"

    def __init__(self, count: int = 50000) -> None:
        self.count = count

    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
        return Path("mock_large")

    def stream_facts(self, limit: int | None = None):
        total = min(self.count, limit) if limit is not None else self.count
        prov = Provenance(
            source="mock_large",
            source_record_id="rec_0",
            source_uri="http://example.org/large",
            source_version="1.0",
            license="MIT",
            transformation="mock",
            origin=FactOrigin.ASSERTED,
        )
        truth = TruthValue(1.0, 1.0)
        for i in range(total):
            ev_id = f"ev_large_{i}"
            yield SortFact(
                evidence_id=ev_id,
                truth=truth,
                provenance=prov,
                edge_id=ev_id,
                concept=f"concept_{i}",
                perspective=Perspective.TAXONOMIC_KIND,
                sort="entity",
            )


class MockSnapshotAdapter(BaseSourceAdapter):
    """Deterministic mixed CASL + PropertyWorld adapter for snapshot and rollback tests."""

    source_name = "mock_snapshot"

    def __init__(self, count: int = 10, prefix: str = "snap") -> None:
        self.count = count
        self.prefix = prefix

    def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
        return Path("mock_snapshot")

    def stream_facts(self, limit: int | None = None):
        total = min(self.count, limit) if limit is not None else self.count
        prov = Provenance(
            source="mock_snapshot",
            source_record_id="rec_snap",
            source_uri="http://example.org/snap",
            source_version="1.0",
            license="MIT",
            transformation="mock",
            origin=FactOrigin.ASSERTED,
        )
        # Emit alternating SortFact (CASL), PropertyFact (PW), PropertyWorldFact (PW)
        for i in range(total):
            mod = i % 3
            if mod == 0:
                ev_id = f"ev_{self.prefix}_sort_{i}"
                yield SortFact(
                    evidence_id=ev_id,
                    truth=TruthValue(1.0, 0.9),
                    provenance=prov,
                    edge_id=ev_id,
                    concept=f"concept_{self.prefix}_{i}",
                    perspective=Perspective.TAXONOMIC_KIND,
                    sort="entity",
                )
            elif mod == 1:
                prop_id = f"prop_{self.prefix}_{i}"
                ev_id = f"ev_{self.prefix}_prop_{i}"
                yield PropertyFact(
                    evidence_id=ev_id,
                    truth=TruthValue(1.0, 0.9),
                    provenance=prov,
                    edge_id=ev_id,
                    concept=f"concept_{self.prefix}_{i}",
                    perspective=Perspective.FUNCTIONAL_USE,
                    property_id=prop_id,
                    property_name=f"pname_{i}",
                )
            else:
                prop_id = f"prop_{self.prefix}_{i - 1}"
                ev_id = f"ev_{self.prefix}_pw_{i}"
                yield PropertyWorldFact(
                    evidence_id=ev_id,
                    truth=TruthValue(0.9, 0.8),
                    provenance=prov,
                    edge_id=ev_id,
                    property_id=prop_id,
                    perspective=Perspective.FUNCTIONAL_USE,
                    world=f"world_{self.prefix}_{i}",
                )


class TestStreamingPublication(unittest.TestCase):
    def test_promotion_failure_preserves_current_pointer_and_prior_generation(self) -> None:
        """Injects os.replace failure during pointer switch and verifies gen1 stays intact."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "promo_fail"
            orch1 = MultiSourceOrchestrator(adapters=[MockSnapshotAdapter(count=6, prefix="g1")])
            s1 = orch1.run_ingestion(output_dir=out_dir, generation="gen1")

            current_link = out_dir / "current"
            self.assertTrue(current_link.is_symlink())
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen1"))
            gen1_digests = _dir_digests(current_link)
            self.assertGreater(len(gen1_digests), 0)

            orch2 = MultiSourceOrchestrator(adapters=[MockSnapshotAdapter(count=9, prefix="g2")])
            with patch("ingestion.orchestrator.os.replace", side_effect=OSError("injected promotion error")):
                with self.assertRaises(OSError):
                    orch2.run_ingestion(output_dir=out_dir, generation="gen2")

            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen1"))
            self.assertEqual(_dir_digests(current_link), gen1_digests)
            self.assertEqual(list(out_dir.glob(".work-*")), [])
            self.assertEqual(list(out_dir.glob(".current.tmp-*")), [])
            self.assertFalse((out_dir / "generations" / "gen2").exists())
            self.assertEqual(s1.generation, "gen1")

    def test_immutable_generations_atomic_switch_and_rollback(self) -> None:
        """Verifies immutable coexistence, rollback, corruption rejection, and traversal guard."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "rollback_test"
            MultiSourceOrchestrator(
                adapters=[MockSnapshotAdapter(count=6, prefix="alpha")]
            ).run_ingestion(output_dir=out_dir, generation="gen1")
            MultiSourceOrchestrator(
                adapters=[MockSnapshotAdapter(count=9, prefix="beta")]
            ).run_ingestion(output_dir=out_dir, generation="gen2")

            gen1_dir = out_dir / "generations" / "gen1"
            gen2_dir = out_dir / "generations" / "gen2"
            current_link = out_dir / "current"

            self.assertTrue(gen1_dir.is_dir())
            self.assertTrue(gen2_dir.is_dir())
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen2"))
            self.assertIn("alpha", (gen1_dir / "canonical_records.jsonl").read_text(encoding="utf-8"))
            self.assertIn("beta", (current_link / "canonical_records.jsonl").read_text(encoding="utf-8"))

            # Roll back to gen1
            MultiSourceOrchestrator.rollback_generation(out_dir, "gen1")
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen1"))
            self.assertIn("alpha", (current_link / "canonical_records.jsonl").read_text(encoding="utf-8"))

            # Corrupt gen2/V_CASL_Facts.metta and verify switch_generation rejects it
            corrupt_casl = gen2_dir / "V_CASL_Facts.metta"
            corrupt_casl.write_text("; CORRUPTED\n", encoding="utf-8")
            with self.assertRaises(ContractValidationError):
                MultiSourceOrchestrator.switch_generation(out_dir, "gen2")
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen1"))

            # Reject unsafe generation names (path traversal)
            for unsafe in ("../escape", "..", ".", "", "a/b"):
                with self.assertRaises(ValueError):
                    MultiSourceOrchestrator.switch_generation(out_dir, unsafe)
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "gen1"))

    def test_consecutive_identical_and_removed_fact_snapshots(self) -> None:
        """Verifies non-zero manifest counts on identical runs and clean deletion on removed-fact runs."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "clean_slate"
            orch_full = MultiSourceOrchestrator(
                adapters=[MockSnapshotAdapter(count=10, prefix="snap")]
            )

            # Run 1: 10 facts
            s1 = orch_full.run_ingestion(output_dir=out_dir, generation="run1")
            m1 = json.loads((out_dir / "current" / "run_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(s1.total_jsonl_facts, 10)
            self.assertEqual(m1["summary"]["total_jsonl_facts"], 10)
            self.assertGreater(m1["summary"]["total_casl_facts"], 0)
            self.assertGreater(m1["summary"]["total_property_world_facts"], 0)

            # Run 2: identical inputs -> manifest MUST report full non-zero counts matching JSONL
            s2 = orch_full.run_ingestion(output_dir=out_dir, generation="run2")
            m2 = json.loads((out_dir / "current" / "run_manifest.json").read_text(encoding="utf-8"))
            jsonl_lines_2 = [
                ln for ln in (out_dir / "current" / "canonical_records.jsonl").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(len(jsonl_lines_2), 10)
            self.assertEqual(s2.total_jsonl_facts, 10)
            self.assertEqual(m2["summary"]["total_jsonl_facts"], 10)
            self.assertEqual(m2["summary"]["total_casl_facts"], m1["summary"]["total_casl_facts"])
            self.assertEqual(
                m2["summary"]["total_property_world_facts"],
                m1["summary"]["total_property_world_facts"],
            )

            # Run 3: 4 facts removed (6 remaining) -> current omits deleted facts, run1 retains 10
            orch_reduced = MultiSourceOrchestrator(
                adapters=[MockSnapshotAdapter(count=6, prefix="snap")]
            )
            s3 = orch_reduced.run_ingestion(output_dir=out_dir, generation="run3")
            m3 = json.loads((out_dir / "current" / "run_manifest.json").read_text(encoding="utf-8"))
            jsonl_lines_3 = [
                ln for ln in (out_dir / "current" / "canonical_records.jsonl").read_text(encoding="utf-8").splitlines()
                if ln.strip()
            ]
            self.assertEqual(len(jsonl_lines_3), 6)
            self.assertEqual(s3.total_jsonl_facts, 6)
            self.assertEqual(m3["summary"]["total_jsonl_facts"], 6)
            self.assertEqual(m3["summary"]["total_casl_facts"], 2)
            self.assertEqual(m3["summary"]["total_property_world_facts"], 4)

            gen1_lines = [
                ln
                for ln in (out_dir / "generations" / "run1" / "canonical_records.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
                if ln.strip()
            ]
            self.assertEqual(len(gen1_lines), 10)

    def test_jsonl_evidence_ids_match_union_of_metta_outputs(self) -> None:
        """Asserts set(canonical_records.jsonl evidence_ids) == set(CASL ids) | set(PW ids)."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "parity_test"
            orchestrator = MultiSourceOrchestrator()
            summary = orchestrator.run_ingestion(output_dir=out_dir)

            current_dir = out_dir / "current"
            jsonl_path = current_dir / "canonical_records.jsonl"
            casl_path = current_dir / "V_CASL_Facts.metta"
            pw_path = current_dir / "V_PropertyWorldKB.metta"
            manifest_path = current_dir / "run_manifest.json"

            jsonl_ids: set[str] = set()
            jsonl_count = 0
            for line in jsonl_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                jsonl_count += 1
                jsonl_ids.add(json.loads(line)["evidence_id"])

            def _extract_primary_metta_ids(path: Path) -> set[str]:
                ids: set[str] = set()
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line or line.startswith(";"):
                        continue
                    if line.startswith("(: ") and " (≞ " in line:
                        ev_id = line.split()[1]
                        if not ev_id.endswith("_provenance"):
                            ids.add(ev_id)
                return ids

            casl_ids = _extract_primary_metta_ids(casl_path)
            pw_ids = _extract_primary_metta_ids(pw_path)

            self.assertEqual(jsonl_count, len(jsonl_ids))
            self.assertEqual(jsonl_count, summary.total_raw_records)
            self.assertGreater(len(casl_ids), 0)
            self.assertGreater(len(pw_ids), 0)
            self.assertEqual(jsonl_ids, casl_ids | pw_ids)

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["contract_version"], CONTRACT_VERSION)
            self.assertEqual(manifest["validation"]["status"], "PASSED")

    def test_memory_growth_bounded_across_increasing_scales(self) -> None:
        """Measures Python heap & RSS growth at 10k, 50k, and 150k records (15x scale)."""
        checkpoints = (10_000, 50_000, 150_000)
        samples: dict[int, tuple[int, int, float]] = {}

        class CheckpointedLargeAdapter(MockLargeStreamAdapter):
            def stream_facts(self, limit: int | None = None):
                for idx, fact in enumerate(super().stream_facts(limit=limit), start=1):
                    yield fact
                    if idx in checkpoints:
                        cur_b, peak_b = tracemalloc.get_traced_memory()
                        samples[idx] = (cur_b, peak_b, _get_process_rss_mb())

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "scale_150k"
            orchestrator = MultiSourceOrchestrator(
                adapters=[CheckpointedLargeAdapter(count=150_000)]
            )
            self.assertFalse(hasattr(orchestrator, "all_emitted_facts"))

            gc.collect()
            tracemalloc.start()
            try:
                summary = orchestrator.run_ingestion(output_dir=out_dir)
                end_cur, end_peak = tracemalloc.get_traced_memory()
            finally:
                tracemalloc.stop()

            self.assertEqual(summary.total_casl_facts, 150_000)
            self.assertEqual(summary.total_jsonl_facts, 150_000)
            self.assertEqual(set(samples.keys()), set(checkpoints))

            cur_10k, peak_10k, _ = samples[10_000]
            cur_150k, peak_150k, rss_150k = samples[150_000]

            peak_rss_mb = max(rss_150k, _get_process_rss_mb())
            self.assertLess(peak_rss_mb, 400.0, f"Peak RSS {peak_rss_mb:.2f}MB exceeded 400MB")

            peak_growth_bytes = max(peak_150k, end_peak) - peak_10k
            live_growth_bytes = max(cur_150k, end_cur) - cur_10k
            self.assertLess(
                peak_growth_bytes,
                5 * 1024 * 1024,
                f"Heap peak grew by {peak_growth_bytes / (1024 * 1024):.2f}MB from 10k to 150k records",
            )
            self.assertLess(
                live_growth_bytes,
                5 * 1024 * 1024,
                f"Live Python heap grew by {live_growth_bytes / (1024 * 1024):.2f}MB from 10k to 150k records",
            )

    def test_canonical_records_primary_and_explicit_aliases(self) -> None:
        """Verifies canonical_records.jsonl is real and aliases are relative symlinks."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "alias_test"
            summary = MultiSourceOrchestrator().run_ingestion(
                limit_per_source=2,
                output_dir=out_dir,
            )

            gen_dir = out_dir / "generations" / summary.generation
            primary_jsonl = gen_dir / "canonical_records.jsonl"
            primary_casl = gen_dir / "V_CASL_Facts.metta"
            primary_pw = gen_dir / "V_PropertyWorldKB.metta"

            alias_jsonl = gen_dir / "canonical_facts.jsonl"
            alias_casl = gen_dir / "AlgebraicSpecificationKB.metta"
            alias_pw = gen_dir / "PropertyWorldKB.metta"

            for primary in (primary_jsonl, primary_casl, primary_pw):
                self.assertTrue(primary.is_file())
                self.assertFalse(primary.is_symlink())

            for alias, expected_target, primary in (
                (alias_jsonl, "canonical_records.jsonl", primary_jsonl),
                (alias_casl, "V_CASL_Facts.metta", primary_casl),
                (alias_pw, "V_PropertyWorldKB.metta", primary_pw),
            ):
                self.assertTrue(alias.is_symlink())
                self.assertEqual(os.readlink(alias), expected_target)
                self.assertEqual(alias.read_bytes(), primary.read_bytes())

    def test_disk_key_set_standalone_sink_deduplication(self) -> None:
        """Verifies DiskKeySet, JsonlFileSink, and MettaFileSink deduplicate without in-memory sets."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            key_dir = Path(tmp_dir) / "keyset"
            with DiskKeySet(db_dir=key_dir, batch_size=3) as key_set:
                for i in range(7):
                    self.assertTrue(key_set.contains_or_add(f"k_{i}"))
                for i in range(7):
                    self.assertFalse(key_set.contains_or_add(f"k_{i}"))

            target_jsonl = Path(tmp_dir) / "test.jsonl"
            prov = Provenance("test", "rec1", "http://uri", "1.0", "MIT", "test", FactOrigin.ASSERTED)
            f1 = SortFact("ev_sink_1", TruthValue(1.0, 1.0), prov, "ev_sink_1", "c1", Perspective.TAXONOMIC_KIND, "s1")
            f2 = SortFact("ev_sink_2", TruthValue(1.0, 1.0), prov, "ev_sink_2", "c2", Perspective.TAXONOMIC_KIND, "s2")

            with JsonlFileSink(target_jsonl, buffer_size=2) as sink:
                self.assertFalse(hasattr(sink, "_seen_keys"))
                self.assertTrue(sink.write_fact(f1))
                self.assertFalse(target_jsonl.exists())
                self.assertTrue(sink.write_fact(f2))
                self.assertTrue(target_jsonl.exists())
                self.assertFalse(sink.write_fact(f1))

            # Re-open standalone sink on existing file: loads existing keys via DiskKeySet
            with JsonlFileSink(target_jsonl, buffer_size=2) as sink2:
                self.assertFalse(sink2.write_fact(f1))
                self.assertFalse(sink2.write_fact(f2))

            lines = [ln for ln in target_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(lines), 2)

            target_metta = Path(tmp_dir) / "test.metta"
            with MettaFileSink(target_metta, buffer_size=2) as msink:
                self.assertFalse(hasattr(msink, "_seen_keys"))
                self.assertTrue(msink.write_fact(f1))
                self.assertFalse(msink.write_fact(f1))

            # Standalone StreamingRecordValidator uses SQLite, not in-memory collections
            validator = StreamingRecordValidator()
            self.assertFalse(hasattr(validator, "evidence_ids"))
            validator.validate_record(f1)
            with self.assertRaises(ContractValidationError):
                validator.validate_record(f1)
            validator.close()

    def test_dangling_reference_rejection_and_rollback(self) -> None:
        """Emits a dangling PropertyWorldFact; asserts ContractValidationError and clean rollback."""
        class DanglingRefAdapter(BaseSourceAdapter):
            source_name = "dangling_adapter"

            def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                return Path("dangling")

            def stream_facts(self, limit: int | None = None):
                prov = Provenance(
                    source="dangling_adapter",
                    source_record_id="rec_dang_1",
                    source_uri="http://example.org/dangling",
                    source_version="1.0",
                    license="MIT",
                    transformation="mock",
                    origin=FactOrigin.ASSERTED,
                )
                yield PropertyFact(
                    evidence_id="ev_prop_good",
                    truth=TruthValue(1.0, 1.0),
                    provenance=prov,
                    edge_id="ev_prop_good",
                    concept="car",
                    perspective=Perspective.FUNCTIONAL_USE,
                    property_id="prop_transport",
                    property_name="transportation",
                )
                yield PropertyWorldFact(
                    evidence_id="ev_pw_bad",
                    truth=TruthValue(1.0, 1.0),
                    provenance=prov,
                    edge_id="ev_pw_bad",
                    property_id="prop_ghost",
                    perspective=Perspective.FUNCTIONAL_USE,
                    world="world_urban",
                )

        orchestrator = MultiSourceOrchestrator(adapters=[DanglingRefAdapter()])

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "dangling_test"
            with self.assertRaises(ContractValidationError) as ctx:
                orchestrator.run_ingestion(output_dir=out_dir, generation="bad_gen")

            self.assertIn("property world references missing property: prop_ghost", str(ctx.exception))
            self.assertEqual(list(out_dir.glob(".work-*")), [])
            self.assertFalse((out_dir / "current").exists())
            self.assertFalse((out_dir / "generations" / "bad_gen").exists())

    def test_interrupted_run_preserves_existing_publication(self) -> None:
        """Simulates mid-run adapter crash after prior publication; verifies prior current is intact."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "preserve_test"
            MultiSourceOrchestrator(
                adapters=[MockSnapshotAdapter(count=6, prefix="base")]
            ).run_ingestion(output_dir=out_dir, generation="base_gen")

            current_link = out_dir / "current"
            baseline_digests = _dir_digests(current_link)

            class CrashingAdapter(BaseSourceAdapter):
                source_name = "crashing_adapter"

                def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                    return Path("crash")

                def stream_facts(self, limit: int | None = None):
                    prov = Provenance(
                        source="crashing_adapter",
                        source_record_id="c1",
                        source_uri="http://crash.org",
                        source_version="1.0",
                        license="MIT",
                        transformation="test",
                        origin=FactOrigin.ASSERTED,
                    )
                    yield SortFact(
                        evidence_id="ev_mid_1",
                        truth=TruthValue(1.0, 1.0),
                        provenance=prov,
                        edge_id="ev_mid_1",
                        concept="mid",
                        perspective=Perspective.TAXONOMIC_KIND,
                        sort="entity",
                    )
                    raise RuntimeError("Simulated mid-stream failure")

            with self.assertRaises(RuntimeError):
                MultiSourceOrchestrator(adapters=[CrashingAdapter()]).run_ingestion(
                    output_dir=out_dir,
                    generation="crashed_gen",
                )

            self.assertEqual(list(out_dir.glob(".work-*")), [])
            self.assertFalse((out_dir / "generations" / "crashed_gen").exists())
            self.assertEqual(os.readlink(current_link), os.path.join("generations", "base_gen"))
            self.assertEqual(_dir_digests(current_link), baseline_digests)

    def test_cli_format_selection_and_dry_run(self) -> None:
        """Verifies CLI flags --format (jsonl, metta, all), --generation, and --dry-run."""
        cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{PIPELINE_ROOT.parents[1]}:{env.get('PYTHONPATH', '')}"

        # Test 1: format=jsonl + explicit generation
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_jsonl"
            cmd = [
                sys.executable,
                str(cli_path),
                "--sources", "conceptnet",
                "--output-dir", str(out_dir),
                "--format", "jsonl",
                "--generation", "cli-jsonl-1",
                "--limit", "2",
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.assertEqual(res.returncode, 0, f"CLI error: {res.stderr}")
            self.assertIn("Generation:", res.stdout)
            self.assertIn("Current Pointer:", res.stdout)
            current_dir = out_dir / "current"
            self.assertTrue((current_dir / "canonical_records.jsonl").exists())
            self.assertTrue((current_dir / "canonical_facts.jsonl").is_symlink())
            self.assertFalse((current_dir / "V_CASL_Facts.metta").exists())
            self.assertFalse((current_dir / "V_PropertyWorldKB.metta").exists())

        # Test 2: format=metta
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_metta"
            cmd = [
                sys.executable,
                str(cli_path),
                "--sources", "conceptnet",
                "--output-dir", str(out_dir),
                "--format", "metta",
                "--limit", "2",
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.assertEqual(res.returncode, 0, f"CLI error: {res.stderr}")
            current_dir = out_dir / "current"
            self.assertFalse((current_dir / "canonical_records.jsonl").exists())
            self.assertTrue((current_dir / "V_CASL_Facts.metta").exists())
            self.assertTrue((current_dir / "V_PropertyWorldKB.metta").exists())
            self.assertTrue((current_dir / "AlgebraicSpecificationKB.metta").is_symlink())
            self.assertTrue((current_dir / "PropertyWorldKB.metta").is_symlink())

        # Test 3: --dry-run
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_dryrun"
            cmd = [
                sys.executable,
                str(cli_path),
                "--sources", "conceptnet",
                "--output-dir", str(out_dir),
                "--limit", "2",
                "--dry-run",
            ]
            res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
            self.assertEqual(res.returncode, 0, f"CLI error: {res.stderr}")
            self.assertIn("[Dry Run]", res.stdout)
            self.assertFalse((out_dir / "current").exists())
            self.assertFalse((out_dir / "generations").exists())
            self.assertEqual(list(out_dir.glob(".work-*")), [])


if __name__ == "__main__":
    unittest.main()
