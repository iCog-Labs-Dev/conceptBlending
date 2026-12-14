"""Integration and unit tests for 5-source ingestion orchestrator, staging, manifest, and CLI under v-predicate/1."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
if str(PIPELINE_ROOT / "python") not in sys.path:
    sys.path.insert(0, str(PIPELINE_ROOT / "python"))

from ingestion.base_adapter import BaseSourceAdapter
from ingestion.orchestrator import IngestionSummary, MultiSourceOrchestrator
from ingestion.sinks import InMemoryTestSink, PathMapSink
from v_predicate_contract import (
    CONTRACT_VERSION,
    FactOrigin,
    Provenance,
)


class TestIngestionOrchestrator(unittest.TestCase):
    def test_orchestrator_initialization_5_sources(self) -> None:
        orchestrator = MultiSourceOrchestrator()
        self.assertEqual(len(orchestrator.adapters), 5)
        source_names = {a.source_name for a in orchestrator.adapters}
        self.assertEqual(
            source_names,
            {"wordnet", "gene_ontology", "chebi", "openmath", "conceptnet"},
        )

    def test_multisource_offline_run_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "output"
            orchestrator = MultiSourceOrchestrator()
            summary = orchestrator.run_ingestion(
                limit_per_source=3,
                download=False,
                output_dir=out_dir,
            )

            self.assertIsInstance(summary, IngestionSummary)
            self.assertGreater(summary.total_casl_facts, 0)
            self.assertGreater(summary.total_property_world_facts, 0)
            self.assertGreater(summary.total_jsonl_facts, 0)
            self.assertTrue(summary.generation)

            current_dir = out_dir / "current"
            self.assertTrue(current_dir.is_symlink())
            self.assertTrue(current_dir.is_dir())

            # Check generated KB files via current symlink
            canonical_records = current_dir / "canonical_records.jsonl"
            canonical_jsonl = current_dir / "canonical_facts.jsonl"
            canonical_casl = current_dir / "V_CASL_Facts.metta"
            canonical_pw = current_dir / "V_PropertyWorldKB.metta"
            casl_kb = current_dir / "AlgebraicSpecificationKB.metta"
            pw_kb = current_dir / "PropertyWorldKB.metta"
            quality_file = current_dir / "quality_report.json"
            manifest_file = current_dir / "run_manifest.json"

            self.assertTrue(canonical_records.exists())
            self.assertTrue(canonical_jsonl.exists())
            self.assertTrue(canonical_casl.exists())
            self.assertTrue(canonical_pw.exists())
            self.assertTrue(casl_kb.exists())
            self.assertTrue(pw_kb.exists())
            self.assertTrue(quality_file.exists())
            self.assertTrue(manifest_file.exists())
            self.assertGreater(canonical_records.stat().st_size, 0)
            self.assertGreater(canonical_jsonl.stat().st_size, 0)
            self.assertGreater(canonical_casl.stat().st_size, 0)
            self.assertGreater(canonical_pw.stat().st_size, 0)
            self.assertGreater(casl_kb.stat().st_size, 0)
            self.assertGreater(pw_kb.stat().st_size, 0)

            # Atomic staging/work directory must NOT be left over
            self.assertFalse((out_dir / ".staging").exists())
            self.assertEqual(list(out_dir.glob(".work-*")), [])

            # Verify manifest content
            manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            self.assertEqual(manifest["contract_version"], CONTRACT_VERSION)
            self.assertEqual(manifest["generation"], summary.generation)
            self.assertEqual(manifest["validation"]["status"], "PASSED")
            self.assertEqual(manifest["validation"]["error_count"], 0)
            self.assertIn("sources", manifest)
            self.assertIn("conceptnet", manifest["sources"])
            self.assertIn("wordnet", manifest["sources"])
            self.assertIn("output_files", manifest)
            manifest_filenames = {f["filename"] for f in manifest["output_files"]}
            self.assertTrue(
                {
                    "canonical_records.jsonl",
                    "canonical_facts.jsonl",
                    "V_CASL_Facts.metta",
                    "V_PropertyWorldKB.metta",
                    "AlgebraicSpecificationKB.metta",
                    "PropertyWorldKB.metta",
                    "quality_report.json",
                }.issubset(manifest_filenames)
            )
            self.assertIn("quality_summary", manifest)

    def test_in_memory_test_sink_and_alias(self) -> None:
        # Rule 9: PathMapSink is an alias of InMemoryTestSink
        self.assertIs(PathMapSink, InMemoryTestSink)
        sink = InMemoryTestSink()
        orchestrator = MultiSourceOrchestrator(sinks=[sink])

        with tempfile.TemporaryDirectory() as tmp_dir:
            summary = orchestrator.run_ingestion(
                sources=["conceptnet"],
                limit_per_source=3,
                output_dir=Path(tmp_dir),
            )
            facts = sink.get_written_facts()
            self.assertGreater(len(facts), 0)

    def test_fact_deduplication_and_idempotence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "dedup"
            orchestrator = MultiSourceOrchestrator()

            # First run
            summary_1 = orchestrator.run_ingestion(
                sources=["conceptnet"],
                limit_per_source=4,
                output_dir=out_dir,
            )
            current_dir = out_dir / "current"
            casl_kb = current_dir / "AlgebraicSpecificationKB.metta"
            pw_kb = current_dir / "PropertyWorldKB.metta"
            jsonl_kb = current_dir / "canonical_records.jsonl"
            casl_lines_1 = casl_kb.read_text(encoding="utf-8").splitlines()
            pw_lines_1 = pw_kb.read_text(encoding="utf-8").splitlines()
            jsonl_lines_1 = jsonl_kb.read_text(encoding="utf-8").splitlines()
            manifest_1 = json.loads((current_dir / "run_manifest.json").read_text(encoding="utf-8"))

            # Second run into same output dir (clean-slate generation, deterministic output + accurate manifest)
            summary_2 = orchestrator.run_ingestion(
                sources=["conceptnet"],
                limit_per_source=4,
                output_dir=out_dir,
            )
            casl_lines_2 = casl_kb.read_text(encoding="utf-8").splitlines()
            pw_lines_2 = pw_kb.read_text(encoding="utf-8").splitlines()
            jsonl_lines_2 = jsonl_kb.read_text(encoding="utf-8").splitlines()
            manifest_2 = json.loads((current_dir / "run_manifest.json").read_text(encoding="utf-8"))

            self.assertNotEqual(summary_1.generation, summary_2.generation)
            self.assertEqual(casl_lines_1, casl_lines_2)
            self.assertEqual(pw_lines_1, pw_lines_2)
            self.assertEqual(jsonl_lines_1, jsonl_lines_2)
            self.assertGreater(manifest_2["summary"]["total_jsonl_facts"], 0)
            self.assertEqual(
                manifest_2["summary"]["total_jsonl_facts"],
                manifest_1["summary"]["total_jsonl_facts"],
            )
            self.assertEqual(
                manifest_2["summary"]["total_casl_facts"],
                manifest_1["summary"]["total_casl_facts"],
            )
            self.assertEqual(
                manifest_2["summary"]["total_property_world_facts"],
                manifest_1["summary"]["total_property_world_facts"],
            )

    def test_metta_syntax_and_balancing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "syntax_check"
            orchestrator = MultiSourceOrchestrator()
            orchestrator.run_ingestion(
                limit_per_source=5,
                output_dir=out_dir,
            )

            for metta_file in (out_dir / "current").glob("*.metta"):
                content = metta_file.read_text(encoding="utf-8")
                self.assertEqual(content.count("("), content.count(")"))
                for line in content.splitlines():
                    line = line.strip()
                    if line and not line.startswith(";"):
                        self.assertTrue(line.startswith("(") and line.endswith(")"))

    def test_validation_rollback_cleans_staging(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "staging_rollback"

            # Create an adapter that yields an invalid fact violating symbol rules
            mock_adapter = MagicMock()
            mock_adapter.source_name = "mock_bad"
            mock_adapter.fetch.return_value = Path("dummy")

            # Yield a SortFact with illegal symbol characters (violating _SYMBOL)
            prov = Provenance(
                source="mock",
                source_record_id="bad_1",
                source_uri="http://bad.org",
                source_version="1.0",
                license="MIT",
                transformation="test",
                origin=FactOrigin.ASSERTED,
            )

            class BadRecord:
                evidence_id = "bad evidence id with spaces"  # illegal symbol!
                kind = None

            mock_adapter.stream_facts.return_value = iter([BadRecord()])

            orchestrator = MultiSourceOrchestrator(adapters=[mock_adapter])

            with self.assertRaises(Exception):
                orchestrator.run_ingestion(output_dir=out_dir)

            # Staging/work directories must be cleaned up on failure
            self.assertFalse((out_dir / ".staging").exists())
            self.assertEqual(list(out_dir.glob(".work-*")), [])
            self.assertFalse((out_dir / "current").exists())

    def test_incomplete_legacy_adapter_fails_instead_of_dropping_facts(self) -> None:
        class IncompleteLegacyAdapter(BaseSourceAdapter):
            source_name = "incomplete_legacy"

            def fetch(self, download: bool = False, cache_dir: Path | None = None) -> Path:
                return Path("unused")

            def extract_raw_records(self, limit: int | None = None):
                yield {"concept": "must_not_be_silently_dropped"}

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "incomplete_legacy"
            orchestrator = MultiSourceOrchestrator(adapters=[IncompleteLegacyAdapter()])

            with self.assertRaisesRegex(TypeError, "complete legacy transformation hooks"):
                orchestrator.run_ingestion(output_dir=out_dir)

            self.assertFalse((out_dir / ".staging").exists())
            self.assertEqual(list(out_dir.glob(".work-*")), [])

    def test_cli_invocation_all_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_out"
            cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"

            cmd = [
                sys.executable,
                str(cli_path),
                "--sources",
                "all",
                "--output-dir",
                str(out_dir),
                "--limit",
                "2",
                "--verbose",
            ]
            env = os.environ.copy()
            env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{PIPELINE_ROOT.parents[1]}:{env.get('PYTHONPATH', '')}"
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
                env=env,
            )

            self.assertEqual(result.returncode, 0, f"CLI stderr: {result.stderr}")
            current_dir = out_dir / "current"
            self.assertTrue((current_dir / "canonical_records.jsonl").exists())
            self.assertTrue((current_dir / "AlgebraicSpecificationKB.metta").exists())
            self.assertTrue((current_dir / "PropertyWorldKB.metta").exists())
            self.assertTrue((current_dir / "quality_report.json").exists())
            self.assertTrue((current_dir / "run_manifest.json").exists())
            self.assertIn("Ingestion Complete", result.stdout)
            self.assertIn("Generation:", result.stdout)
            self.assertIn("Current Pointer:", result.stdout)
            self.assertIn("Quality Report:", result.stdout)

    def test_cli_invocation_conceptnet(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir) / "cli_cnet"
            cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"

            cmd = [
                sys.executable,
                str(cli_path),
                "--sources",
                "conceptnet",
                "--output-dir",
                str(out_dir),
                "--limit",
                "3",
            ]
            env = os.environ.copy()
            env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{PIPELINE_ROOT.parents[1]}:{env.get('PYTHONPATH', '')}"
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
                env=env,
            )

            self.assertEqual(result.returncode, 0, f"CLI stderr: {result.stderr}")
            self.assertTrue((out_dir / "current" / "run_manifest.json").exists())

    def test_cli_default_output_dir_preserves_kb_generated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            cwd_dir = Path(tmp_dir)
            cli_path = PIPELINE_ROOT / "python" / "ingestion" / "ingest_cli.py"
            env = os.environ.copy()
            env["PYTHONPATH"] = f"{PIPELINE_ROOT}/python:{PIPELINE_ROOT.parents[1]}:{env.get('PYTHONPATH', '')}"

            result = subprocess.run(
                [
                    sys.executable,
                    str(cli_path),
                    "--sources",
                    "openmath",
                    "--limit",
                    "5",
                ],
                cwd=str(cwd_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
                env=env,
            )

            self.assertEqual(result.returncode, 0, f"CLI stderr: {result.stderr}\nstdout: {result.stdout}")
            canonical_jsonl = cwd_dir / "kb" / "generated" / "current" / "canonical_records.jsonl"
            self.assertTrue(canonical_jsonl.is_file(), f"Expected default output file at {canonical_jsonl}")
            self.assertGreater(canonical_jsonl.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
