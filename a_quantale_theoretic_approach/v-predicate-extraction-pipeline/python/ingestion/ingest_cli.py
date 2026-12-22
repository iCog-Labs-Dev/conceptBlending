#!/usr/bin/env python3
"""Unified Command-Line Interface for Knowledge Ingestion into Conceptual Blending AtomSpaces."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import List, Optional

from ingestion.acquisition import SourceAcquisitionError
from ingestion.orchestrator import MultiSourceOrchestrator
from v_predicate_contract import ContractValidationError


def parse_sources(source_str: str) -> Optional[List[str]]:
    """Parse comma-separated source tokens into canonical source name strings."""
    tokens = [s.strip().lower() for s in source_str.split(",") if s.strip()]
    if "all" in tokens:
        return None

    sources: List[str] = []
    mapping = {
        "wordnet": "wordnet",
        "wn": "wordnet",
        "go": "gene_ontology",
        "gene_ontology": "gene_ontology",
        "chebi": "chebi",
        "openmath": "openmath",
        "om": "openmath",
        "conceptnet": "conceptnet",
        "cnet": "conceptnet",
    }

    for tok in tokens:
        if tok in mapping:
            sources.append(mapping[tok])
        else:
            raise ValueError(
                f"Unknown knowledge source: '{tok}'. Valid options: {list(mapping.keys())} or 'all'"
            )

    return sources


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Unified Knowledge Ingestion Pipeline for Conceptual Blending AtomSpaces under v-predicate/1."
    )
    parser.add_argument(
        "--sources",
        type=str,
        default="all",
        help="Comma-separated knowledge sources to ingest ('wordnet,go,chebi,openmath,conceptnet' or 'all'). Default: all",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="kb/generated",
        help="Output directory for generated .metta knowledge bases. Default: kb/generated",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download latest live source ontologies over network instead of bundled fixtures.",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Force re-download of knowledge sources even if valid cache exists.",
    )
    parser.add_argument(
        "--format",
        type=str,
        choices=["all", "metta", "jsonl"],
        default="all",
        help="Output format for knowledge bases ('all', 'metta', 'jsonl'). Default: all",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run streaming and validation without publishing to target directory.",
    )
    parser.add_argument(
        "--generation",
        type=str,
        default=None,
        help="Optional explicit immutable generation identifier (default: auto-generated timestamped ID).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Limit number of records extracted per source (useful for testing).",
    )
    parser.add_argument(
        "--audit-snapshot",
        type=str,
        default=None,
        help="Audit an existing published snapshot directory (or current/ generation) and exit non-zero on failure.",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Enable verbose progress output.",
    )
    return parser


def main(args: Optional[List[str]] = None) -> int:
    parser = build_parser()
    parsed_args = parser.parse_args(args)

    try:
        sources = parse_sources(parsed_args.sources)
    except ValueError as err:
        print(f"Error: {err}", file=sys.stderr)
        return 1

    output_dir = Path(parsed_args.output_dir)

    if parsed_args.verbose:
        src_names = sources if sources else "ALL (wordnet, go, chebi, openmath, conceptnet)"
        print("=== Starting Multi-Source Ingestion ===")
        print(f"Sources: {src_names}")
        print(f"Output Directory: {output_dir}")
        print(f"Output Format: {parsed_args.format}")
        print(f"Dry Run: {parsed_args.dry_run}")
        print(f"Download Live Data: {parsed_args.download}")
        print(f"Record Limit Per Source: {parsed_args.limit}")

    orchestrator = MultiSourceOrchestrator()

    if parsed_args.audit_snapshot:
        try:
            report = orchestrator.audit_snapshot(
                parsed_args.audit_snapshot,
                sources=sources,
                download=parsed_args.download,
                force_refresh=parsed_args.force_refresh,
                strict=False,
            )
        except (FileNotFoundError, ContractValidationError, SourceAcquisitionError) as err:
            print(f"Audit Error: {err}", file=sys.stderr)
            return 1

        status = report["validation"]["status"]
        summary_sec = report["summary"]
        parity_sec = report.get("parity_checks", {})
        print("\n=== Snapshot Audit Complete ===")
        print(f"Snapshot Path:               {Path(parsed_args.audit_snapshot).resolve()}")
        print(f"Validation Status:           {status}")
        print(f"Accepted Facts:              {summary_sec['accepted_facts']}")
        print(f"Rejected Facts:              {summary_sec['rejected_facts']}")
        print(f"Unresolved References:       {summary_sec['unresolved_references']}")
        print(f"Stale Sources:               {summary_sec['stale_sources_count']}")
        print(
            f"Parity Mismatches (J/M):     {parity_sec.get('jsonl_only_count', 0)}/{parity_sec.get('metta_only_count', 0)}"
        )
        if report["validation"]["errors"]:
            print("Errors:")
            for err_msg in report["validation"]["errors"][:10]:
                print(f"  - {err_msg}")
        return 0 if status == "PASSED" else 1

    summary = orchestrator.run_ingestion(
        sources=sources,
        limit_per_source=parsed_args.limit,
        download=parsed_args.download,
        output_dir=output_dir,
        verbose=parsed_args.verbose,
        force_refresh=parsed_args.force_refresh,
        output_format=parsed_args.format,
        dry_run=parsed_args.dry_run,
        generation=parsed_args.generation,
    )

    print("\n=== Ingestion Complete ===")
    if parsed_args.dry_run:
        print("[Dry Run] Streaming validation completed successfully; publication to target directory skipped.")
    print(f"Total Raw Records Extracted: {summary.total_raw_records}")
    print(f"Total Normalized Records:    {summary.total_normalized_records}")
    print(f"Total CASL Facts Written:    {summary.total_casl_facts}")
    print(f"Total Property-World Facts:  {summary.total_property_world_facts}")
    print(f"Total JSONL Facts Written:   {summary.total_jsonl_facts}")
    if summary.generation:
        print(f"Generation:                  {summary.generation}")
    if summary.current_dir:
        print(f"Current Pointer:             {summary.current_dir}")
    if summary.manifest_path:
        print(f"Execution Manifest:          {summary.manifest_path}")
    if summary.quality_report_path:
        print(f"Quality Report:              {summary.quality_report_path}")
    if summary.quality_summary:
        print(
            "Quality Summary:             "
            f"accepted={summary.quality_summary.get('accepted_facts', 0)}, "
            f"dedup={summary.quality_summary.get('duplicates_deduplicated', 0)}, "
            f"conflicts={summary.quality_summary.get('duplicate_conflicts', 0)}"
        )
    if summary.source_summaries:
        print("Source Provenance:")
        for src, info in summary.source_summaries.items():
            art = info.get("artifact")
            prov_type = art.get("provenance_type", "unknown").upper() if art else "N/A"
            sha = art.get("sha256_checksum", "")[:12] if art else "N/A"
            print(f"  - {src}: [{prov_type}] version={info.get('version')} (sha256={sha}...)")
    if summary.output_files:
        print("Generated Files:")
        for out_file in summary.output_files:
            print(f"  - {out_file} ({out_file.stat().st_size if out_file.exists() else 0} bytes)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
