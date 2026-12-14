"""Storage-neutral five-source readiness evaluation, determinism proof, and telemetry."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import resource
import subprocess
import sys
import time
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
import uuid

from .base_adapter import BaseSourceAdapter
from .chebi_adapter import ChebiAdapter
from .conceptnet_adapter import ConceptNetAdapter
from .go_adapter import GeneOntologyAdapter
from .openmath_adapter import OpenMathAdapter
from .orchestrator import IngestionSummary, MultiSourceOrchestrator
from .quality import _file_sha256, audit_snapshot
from .wordnet_adapter import WordNetAdapter
from v_predicate_contract import CONTRACT_VERSION, ContractValidationError

READINESS_REPORT_VERSION = "readiness-report/1"
PIPELINE_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = PIPELINE_ROOT.parents[1]
DEFAULT_PINS_PATH = PIPELINE_ROOT / "benchmarks" / "pinned_sources.json"

_CANONICAL_DETERMINISM_ARTIFACTS: Tuple[str, ...] = (
    "canonical_records.jsonl",
    "V_CASL_Facts.metta",
    "V_PropertyWorldKB.metta",
    "quality_report.json",
)
_MEASURED_OUTPUT_ARTIFACTS: Tuple[str, ...] = (
    "canonical_records.jsonl",
    "V_CASL_Facts.metta",
    "V_PropertyWorldKB.metta",
    "quality_report.json",
    "run_manifest.json",
)
_CANONICAL_FIVE_SOURCES: Tuple[str, ...] = (
    "wordnet",
    "gene_ontology",
    "chebi",
    "openmath",
    "conceptnet",
)

_READINESS_LIMITATIONS: Tuple[str, ...] = (
    "PathMap Rust compilation, radix-256 shard indexing, and FFI query benchmarks remain isolated under Objective 1 KR 1 (out of scope for Issue #116).",
    "ChebiAdapter production URI targets chebi_lite.obo, which provides full chemical taxonomy (is_a) and chemical_state worlds while omitting chebi.obo relationship stanzas (e.g. has_part, has_role) exercised in bundled fixtures.",
    "OpenMathAdapter targets the group1.ocd Content Dictionary (monoids/groups); additional OpenMath CDs require registering extra CD URLs.",
    "WordNetAdapter defaults to curated seed concepts unless full_traversal=True (--full-wordnet) is enabled for exhaustive noun-synset traversal (~82k synsets in WordNet 3.0).",
    "ConceptNet 5.7.0 full assertion dump contains ~34M rows (~475MB gzipped); scheduled weekly CI bounds ConceptNet or total runtime via workflow inputs to stay well under runner limits while reporting exact evaluated vs raw dataset sizes.",
)


class ReadinessEvaluationError(ContractValidationError):
    """Raised when a readiness evaluation fails determinism, domain, provenance, or pin checks."""


@dataclass(frozen=True)
class DomainProbe:
    """Bounded streaming semantic probe checked line-by-line against canonical_records.jsonl."""

    probe_id: str
    domain: str
    source: str
    concept: Optional[str] = None
    concepts: Optional[Tuple[str, ...]] = None
    kind: Optional[str] = None
    perspective: Optional[str] = None
    predicate_prefix: Optional[str] = None
    signature_prefix: Optional[str] = None
    property_name: Optional[str] = None
    world: Optional[str] = None
    origin: Optional[str] = None
    max_confidence: Optional[float] = None
    min_matches: int = 1
    description: str = ""

    def matches(self, record: Mapping[str, Any]) -> bool:
        """Return True when a canonical JSONL record satisfies every probe criterion."""
        prov = record.get("provenance")
        if not isinstance(prov, Mapping) or prov.get("source") != self.source:
            return False
        if self.kind is not None and record.get("kind") != self.kind:
            return False
        if self.concept is not None and record.get("concept") != self.concept:
            return False
        if self.concepts is not None and record.get("concept") not in self.concepts:
            return False
        if self.perspective is not None and record.get("perspective") != self.perspective:
            return False
        if self.predicate_prefix is not None:
            pred = record.get("predicate")
            if not isinstance(pred, str) or not pred.startswith(self.predicate_prefix):
                return False
        if self.signature_prefix is not None:
            sig = record.get("signature")
            if not isinstance(sig, str) or not sig.startswith(self.signature_prefix):
                return False
        if self.property_name is not None and record.get("property_name") != self.property_name:
            return False
        if self.world is not None and record.get("world") != self.world:
            return False
        if self.origin is not None and prov.get("origin") != self.origin:
            return False
        if self.max_confidence is not None:
            truth = record.get("truth")
            if not isinstance(truth, Mapping):
                return False
            conf = truth.get("confidence")
            if (
                isinstance(conf, bool)
                or not isinstance(conf, (int, float))
                or float(conf) > self.max_confidence
            ):
                return False
        return True


DEFAULT_FIVE_SOURCE_PROBES: Tuple[DomainProbe, ...] = (
    DomainProbe(
        probe_id="mathematics_openmath_group_operation",
        domain="mathematics",
        source="openmath",
        concept="group",
        kind="has_operation",
        description="OpenMath algebraic group operations emitted",
    ),
    DomainProbe(
        probe_id="mathematics_openmath_operation_signature",
        domain="mathematics",
        source="openmath",
        kind="operation_signature",
        signature_prefix="(arrow group",
        description="OpenMath algebraic operation signatures emitted",
    ),
    DomainProbe(
        probe_id="mathematics_openmath_group_predicate",
        domain="mathematics",
        source="openmath",
        concept="group",
        kind="has_predicate",
        description="OpenMath algebraic predicates emitted",
    ),
    DomainProbe(
        probe_id="mathematics_openmath_group_axiom",
        domain="mathematics",
        source="openmath",
        concept="group",
        kind="has_axiom",
        description="OpenMath equational group axioms emitted",
    ),
    DomainProbe(
        probe_id="biology_go_atp_process",
        domain="biology",
        source="gene_ontology",
        concepts=(
            "atp_synthesis_coupled_proton_transport",
            "proton_motive_force_driven_atp_synthesis",
        ),
        kind="has_scoped_property",
        description="GO bioenergetics proton-transport process property emitted (GO:0015986)",
    ),
    DomainProbe(
        probe_id="biology_go_membrane_structural_property",
        domain="biology",
        source="gene_ontology",
        concept="mitochondrial_inner_membrane",
        kind="has_scoped_property",
        perspective="structural_composition",
        description="GO cellular component property declared in structural_composition",
    ),
    DomainProbe(
        probe_id="biology_go_cross_perspective_membrane",
        domain="biology",
        source="gene_ontology",
        kind="scoped_property_holds_in",
        perspective="spatial_context",
        world="mitochondrial_inner_membrane",
        description="GO cellular component cross-perspective mapping to spatial_context world",
    ),
    DomainProbe(
        probe_id="chemistry_chebi_phenol_taxonomy",
        domain="chemistry",
        source="chebi",
        concept="phenol",
        kind="has_sort",
        description="ChEBI phenol taxonomic sort emitted",
    ),
    DomainProbe(
        probe_id="chemistry_chebi_phenol_chemical_state",
        domain="chemistry",
        source="chebi",
        concept="phenol",
        kind="has_scoped_property",
        perspective="state_lifecycle",
        property_name="chemical_state",
        description="ChEBI phenol chemical_state property emitted under state_lifecycle",
    ),
    DomainProbe(
        probe_id="commonsense_wordnet_computer_taxonomic",
        domain="commonsense",
        source="wordnet",
        concept="computer",
        kind="has_sort",
        perspective="taxonomic_kind",
        description="WordNet computer taxonomic sort emitted",
    ),
    DomainProbe(
        probe_id="commonsense_wordnet_computer_meronym",
        domain="commonsense",
        source="wordnet",
        concept="computer",
        kind="has_predicate",
        perspective="structural_composition",
        description="WordNet computer compositional meronym predicate emitted",
    ),
    DomainProbe(
        probe_id="commonsense_wordnet_generated_world_bounded",
        domain="commonsense",
        source="wordnet",
        kind="scoped_property_holds_in",
        origin="generated",
        max_confidence=0.85,
        description="WordNet heuristic possible worlds tagged generated with bounded confidence <= 0.85",
    ),
    DomainProbe(
        probe_id="commonsense_conceptnet_predicate",
        domain="commonsense",
        source="conceptnet",
        kind="has_predicate",
        description="ConceptNet commonsense relational predicates emitted with canonical provenance",
    ),
)


def _peak_rss_kib() -> int:
    """Return high-water resident memory in KiB using Linux /proc VmHWM or getrusage."""
    peak_kib = 0
    try:
        ru = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
        if ru > peak_kib:
            peak_kib = ru
    except (OSError, ValueError):
        pass
    try:
        with open("/proc/self/status", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmHWM:"):
                    val = int(line.split()[1])
                    if val > peak_kib:
                        peak_kib = val
                    break
    except (OSError, IndexError, ValueError):
        pass
    return peak_kib


def load_pinned_sources(pins_file: Optional[Union[str, Path]] = None) -> Dict[str, Dict[str, Any]]:
    """Load pinned source snapshot metadata from JSON lockfile."""
    path = Path(pins_file).resolve() if pins_file is not None else DEFAULT_PINS_PATH
    if not path.is_file():
        raise FileNotFoundError(f"Pinned sources configuration not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as err:
        raise ReadinessEvaluationError(f"Invalid JSON in pinned_sources file {path}: {err}") from err
    raw_sources = payload.get("sources") if isinstance(payload, dict) else None
    if not isinstance(raw_sources, dict):
        raise ReadinessEvaluationError(f"Invalid pinned_sources schema in {path}")
    return {str(k): dict(v) for k, v in raw_sources.items() if isinstance(v, dict)}


def _build_pinned_adapters(
    pins: Mapping[str, Mapping[str, Any]],
    *,
    cache_root: Optional[Path],
    download: bool,
    wordnet_full_traversal: bool,
) -> List[BaseSourceAdapter]:
    """Instantiate fresh adapters wired to explicit cache dirs and pinned URI/SHA-256 specs."""

    def _pin_args(src_key: str) -> Tuple[Optional[Path], Optional[str], Optional[str]]:
        pin = pins.get(src_key, {})
        c_dir = (cache_root / src_key).resolve() if cache_root is not None else None
        uri = str(pin["source_uri"]) if (download and pin.get("source_uri")) else None
        sha = str(pin["production_sha256"]) if (download and pin.get("production_sha256")) else None
        return c_dir, uri, sha

    wn_cache, wn_uri, wn_sha = _pin_args("wordnet")
    go_cache, go_uri, go_sha = _pin_args("gene_ontology")
    ch_cache, ch_uri, ch_sha = _pin_args("chebi")
    om_cache, om_uri, om_sha = _pin_args("openmath")
    cn_cache, cn_uri, cn_sha = _pin_args("conceptnet")

    return [
        WordNetAdapter(
            full_traversal=wordnet_full_traversal,
            cache_dir=wn_cache,
            source_uri=wn_uri,
            expected_sha256=wn_sha,
        ),
        GeneOntologyAdapter(cache_dir=go_cache, source_uri=go_uri, expected_sha256=go_sha),
        ChebiAdapter(cache_dir=ch_cache, source_uri=ch_uri, expected_sha256=ch_sha),
        OpenMathAdapter(cache_dir=om_cache, source_uri=om_uri, expected_sha256=om_sha),
        ConceptNetAdapter(cache_dir=cn_cache, source_uri=cn_uri, expected_sha256=cn_sha),
    ]


def evaluate_domain_probes(
    jsonl_path: Union[str, Path],
    probes: Sequence[DomainProbe] = DEFAULT_FIVE_SOURCE_PROBES,
) -> Dict[str, Any]:
    """Stream canonical_records.jsonl once in O(1) RAM and verify domain & cross-perspective probes."""
    path = Path(jsonl_path)
    if not path.is_file():
        raise FileNotFoundError(f"Canonical JSONL file not found for domain audit: {path}")

    counts = [0] * len(probes)
    if probes:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line_no, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as err:
                    raise ReadinessEvaluationError(
                        f"Malformed JSON on {path.name} line {line_no}: {err}"
                    ) from err
                if not isinstance(rec, dict):
                    raise ReadinessEvaluationError(
                        f"Expected JSON object on {path.name} line {line_no}"
                    )
                for idx, probe in enumerate(probes):
                    if probe.matches(rec):
                        counts[idx] += 1

    checks: List[Dict[str, Any]] = []
    all_passed = True
    for probe, matched in zip(probes, counts):
        passed = matched >= probe.min_matches
        if not passed:
            all_passed = False
        checks.append(
            {
                "probe_id": probe.probe_id,
                "domain": probe.domain,
                "source": probe.source,
                "matched_records": matched,
                "min_matches": probe.min_matches,
                "passed": passed,
                "description": probe.description,
            }
        )
    return {
        "all_passed": all_passed,
        "checks_count": len(checks),
        "checks": checks,
    }


def _collect_run_artifacts(current_dir: Path) -> Tuple[Dict[str, int], Dict[str, str]]:
    """Measure output byte sizes and compute streaming SHA-256 digests."""
    sizes: Dict[str, int] = {}
    digests: Dict[str, str] = {}
    for filename in _MEASURED_OUTPUT_ARTIFACTS:
        fpath = current_dir / filename
        if fpath.is_file():
            sizes[filename] = int(fpath.stat().st_size)
            if filename in _CANONICAL_DETERMINISM_ARTIFACTS:
                digests[filename] = _file_sha256(fpath)
    return sizes, digests


def _verify_pinned_lineage(
    lineage: Mapping[str, Mapping[str, Any]],
    pins: Mapping[str, Mapping[str, Any]],
    *,
    expected_sources: Sequence[str],
    source_counts: Mapping[str, Mapping[str, Any]],
    download: bool,
    enforce_hashes: bool = True,
) -> Tuple[Dict[str, Any], List[str]]:
    """Verify snapshot artifact digests, versions, URIs, and source completeness against pins."""
    errors: List[str] = []
    checked_sources: Dict[str, Dict[str, Any]] = {}

    expected_set = set(expected_sources)
    actual_set = set(lineage.keys())
    missing_sources = sorted(expected_set - actual_set)
    extra_sources = sorted(actual_set - expected_set)
    if missing_sources:
        errors.append(f"Missing required sources in snapshot lineage: {missing_sources}")
    if extra_sources:
        errors.append(f"Unexpected sources in snapshot lineage: {extra_sources}")

    for src_key in sorted(actual_set):
        meta = lineage[src_key]
        actual_sha = str(meta.get("sha256_checksum", ""))
        actual_ver = str(meta.get("version", "unknown"))
        actual_uri = str(meta.get("uri", ""))
        actual_lic = str(meta.get("license", ""))
        actual_bytes = int(meta.get("byte_size", 0))
        prov_type = str(meta.get("provenance_type", "")).lower()
        emitted_count = int(source_counts.get(src_key, {}).get("jsonl_facts", 0))

        if emitted_count <= 0:
            errors.append(f"Source '{src_key}' emitted 0 accepted facts")
        if download and prov_type == "fixture":
            errors.append(
                f"Source '{src_key}' resolved to FIXTURE provenance during production download=True run"
            )

        pin = pins.get(src_key)
        expected_sha = ""
        pin_status = "SKIPPED" if not enforce_hashes else "UNPINNED"

        if enforce_hashes:
            if pin is None:
                pin_status = "MISSING_PIN"
                errors.append(f"Source '{src_key}' missing from pinned_sources configuration")
            else:
                expected_uri = str(pin.get("source_uri") or "")
                if expected_uri and actual_uri != expected_uri:
                    errors.append(
                        f"Pinned URI mismatch for '{src_key}': expected {expected_uri!r}, got {actual_uri!r}"
                    )
                expected_lic = str(pin.get("license") or "")
                if expected_lic and actual_lic != expected_lic:
                    errors.append(
                        f"Pinned license mismatch for '{src_key}': expected {expected_lic!r}, got {actual_lic!r}"
                    )
                prod_ver = str(pin.get("version") or "").strip()
                if not prod_ver or prod_ver in {"unknown", "rolling-obo-data-version"}:
                    errors.append(
                        f"Source '{src_key}' is missing a concrete pinned version in pinned_sources"
                    )
                else:
                    expected_ver = (
                        prod_ver
                        if download
                        else str(pin.get("fixture_version") or prod_ver).strip()
                    )
                    if not expected_ver or expected_ver in {"unknown", "rolling-obo-data-version"}:
                        errors.append(
                            f"Source '{src_key}' is missing a concrete pinned version in pinned_sources"
                        )
                    elif not actual_ver or actual_ver == "unknown" or actual_ver != expected_ver:
                        errors.append(
                            f"Pinned version mismatch for '{src_key}': expected {expected_ver!r}, got {actual_ver!r}"
                        )

                if not download and pin.get("fixture_byte_size") is not None:
                    exp_size = int(pin["fixture_byte_size"])
                    if actual_bytes != exp_size:
                        errors.append(
                            f"Pinned fixture byte_size mismatch for '{src_key}': "
                            f"expected {exp_size}, got {actual_bytes}"
                        )

                expected_sha = (
                    str(pin.get("production_sha256") or "").strip()
                    if download
                    else str(pin.get("fixture_sha256") or "").strip()
                )
                if expected_sha:
                    if actual_sha == expected_sha:
                        pin_status = "MATCHED"
                    else:
                        pin_status = "MISMATCH"
                        errors.append(
                            f"Pinned SHA-256 mismatch for '{src_key}': "
                            f"expected {expected_sha[:12]}..., got {actual_sha[:12]}..."
                        )
                elif download:
                    pin_status = "UNPINNED_PRODUCTION"
                    errors.append(
                        f"Production source '{src_key}' is missing production_sha256 in pinned_sources"
                    )
                else:
                    pin_status = "VERIFIED"

        checked_sources[src_key] = {
            "provenance_type": prov_type,
            "version": actual_ver,
            "uri": actual_uri,
            "actual_sha256": actual_sha,
            "expected_sha256": expected_sha or None,
            "status": pin_status,
        }

    return {
        "enabled": enforce_hashes,
        "checked_sources": len(checked_sources),
        "pin_mismatch_detected": len(errors) > 0,
        "sources": checked_sources,
    }, errors


def _format_summary_markdown(report: Mapping[str, Any]) -> str:
    """Render concise deterministic Markdown readiness summary alongside JSON report."""
    lines = [
        "# Five-Source Ingestion Readiness Summary",
        "",
        f"- **Report Version**: `{report['report_version']}`",
        f"- **Contract Version**: `{report['contract_version']}`",
        f"- **Status**: **{report['status']}**",
        f"- **Integration Ready**: `{report['integration_ready']}`",
        f"- **Mode**: `{report['mode']}`",
    ]
    scope = report.get("scope", {})
    if isinstance(scope, Mapping) and scope:
        lines.extend(
            [
                "",
                "## Scope & Integration-Ready Gates",
                "",
                f"- **Integration Ready**: `{report['integration_ready']}`",
                f"- **Download (Production)**: `{scope.get('download')}`",
                f"- **Five Canonical Sources**: `{scope.get('five_canonical_sources')}`",
                f"- **Unbounded Limits**: `{scope.get('unbounded')}`",
                f"- **WordNet Full Traversal**: `{scope.get('wordnet_full_traversal')}`",
                f"- **Required Probes Passed**: `{scope.get('required_probes')}`",
                f"- **Pins Verified**: `{scope.get('pins_verified')}`",
                f"- **Deterministic**: `{scope.get('deterministic')}`",
            ]
        )
    lines.extend(
        [
            "",
            "## Runs & Determinism",
            "",
            "| Metric | Run 1 | Run 2 |",
            "| :--- | :--- | :--- |",
        ]
    )
    r1 = report["runs"]["run_1"]
    r2 = report["runs"]["run_2"]
    lines.extend(
        [
            f"| **Elapsed Seconds** | {r1['elapsed_seconds']:.3f}s | {r2['elapsed_seconds']:.3f}s |",
            f"| **Peak RSS (MiB)** | {r1['peak_rss_kib'] / 1024.0:.2f} | {r2['peak_rss_kib'] / 1024.0:.2f} |",
            f"| **Total JSONL Facts** | {r1['summary']['total_jsonl_facts']} | {r2['summary']['total_jsonl_facts']} |",
            f"| **Total CASL Facts** | {r1['summary']['total_casl_facts']} | {r2['summary']['total_casl_facts']} |",
            f"| **Total Property-World Facts** | {r1['summary']['total_property_world_facts']} | {r2['summary']['total_property_world_facts']} |",
            f"| **Total Output Bytes** | {r1['output_sizes']['total_output_bytes']} | {r2['output_sizes']['total_output_bytes']} |",
            "",
            f"- **Determinism Verified**: `{report['determinism']['verified']}`",
            "",
            "## Source Lineage & Counts (Run 1)",
            "",
            "| Source | Version | Provenance | Byte Size | Accepted Facts | SHA-256 |",
            "| :--- | :--- | :--- | ---: | ---: | :--- |",
        ]
    )
    for src_key in sorted(report["source_lineage"]):
        lin = report["source_lineage"][src_key]
        cnt = r1["source_counts"].get(src_key, {}).get("jsonl_facts", 0)
        sha_short = str(lin.get("sha256_checksum", ""))[:16]
        lines.append(
            f"| `{src_key}` | `{lin.get('version', 'unknown')}` | `{lin.get('provenance_type', 'unknown')}` "
            f"| {lin.get('byte_size', 0)} | {cnt} | `{sha_short}...` |"
        )
    lines.extend(["", "## Domain & Cross-Perspective Probes", ""])
    for chk in report["domain_checks"]["checks"]:
        badge = "PASS" if chk["passed"] else "FAIL"
        lines.append(
            f"- **[{badge}]** `{chk['probe_id']}` ({chk['domain']} / `{chk['source']}`): matched {chk['matched_records']}"
        )
    if report["failures"]:
        lines.extend(["", "## Failures", ""])
        for err in report["failures"]:
            lines.append(f"- {err}")
    lines.extend(["", "## Documented Limitations", ""])
    for lim in report["limitations"]:
        lines.append(f"- {lim}")
    lines.append("")
    return "\n".join(lines)


def _execute_single_run_in_process(
    orchestrator: MultiSourceOrchestrator,
    run_dir: Path,
    *,
    sources: Optional[Sequence[str]],
    limit_per_source: Optional[int],
    source_limits: Optional[Mapping[str, Optional[int]]],
    download: bool,
    force_refresh: bool,
    generation: str,
    verbose: bool,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    t0 = time.perf_counter()
    summary: IngestionSummary = orchestrator.run_ingestion(
        sources=list(sources) if sources is not None else None,
        limit_per_source=limit_per_source,
        source_limits=dict(source_limits) if source_limits is not None else None,
        download=download,
        force_refresh=force_refresh,
        output_dir=run_dir,
        output_format="all",
        generation=generation,
        verbose=verbose,
    )
    elapsed = round(time.perf_counter() - t0, 4)
    peak_kib = _peak_rss_kib()

    audit_report = audit_snapshot(run_dir, strict=False)
    current_dir = run_dir / "current"
    file_sizes, digests = _collect_run_artifacts(current_dir)
    source_counts = {
        k: {
            "raw_records": int(v.get("raw_records", 0)),
            "normalized_records": int(v.get("normalized_records", 0)),
            "casl_facts": int(v.get("casl_facts", 0)),
            "property_world_facts": int(v.get("property_world_facts", 0)),
            "jsonl_facts": int(v.get("jsonl_facts", 0)),
        }
        for k, v in sorted(summary.source_summaries.items())
    }
    run_payload = {
        "generation": summary.generation,
        "elapsed_seconds": elapsed,
        "peak_rss_kib": peak_kib,
        "summary": {
            "total_raw_records": summary.total_raw_records,
            "total_normalized_records": summary.total_normalized_records,
            "total_casl_facts": summary.total_casl_facts,
            "total_property_world_facts": summary.total_property_world_facts,
            "total_jsonl_facts": summary.total_jsonl_facts,
        },
        "quality_summary": dict(summary.quality_summary),
        "cross_perspective_mappings": dict(audit_report.get("cross_perspective_mappings", {})),
        "audit_validation": dict(audit_report.get("validation", {})),
        "output_sizes": {
            "total_output_bytes": sum(file_sizes.values()),
            "files": dict(sorted(file_sizes.items())),
        },
        "source_counts": source_counts,
        "manifest_path": str(summary.manifest_path) if summary.manifest_path else None,
        "quality_report_path": str(summary.quality_report_path) if summary.quality_report_path else None,
    }
    return run_payload, audit_report, digests


def _execute_single_run_isolated(
    run_dir: Path,
    *,
    sources: Optional[Sequence[str]],
    limit_per_source: Optional[int],
    source_limits: Optional[Mapping[str, Optional[int]]],
    download: bool,
    force_refresh: bool,
    generation: str,
    wordnet_full_traversal: bool,
    pins_file: Optional[Union[str, Path]],
    verify_pins: bool,
    cache_dir: Optional[Union[str, Path]],
    verbose: bool,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, str]]:
    """Run ingestion + snapshot audit in a fresh Python subprocess for cold-start & true per-run RSS."""
    worker_cfg = {
        "run_dir": str(run_dir),
        "sources": list(sources) if sources is not None else None,
        "limit_per_source": limit_per_source,
        "source_limits": dict(source_limits) if source_limits is not None else None,
        "download": download,
        "force_refresh": force_refresh,
        "generation": generation,
        "wordnet_full_traversal": wordnet_full_traversal,
        "pins_file": str(Path(pins_file).resolve()) if pins_file is not None else None,
        "verify_pins": verify_pins,
        "cache_dir": str(Path(cache_dir).resolve()) if cache_dir is not None else None,
        "verbose": verbose,
    }
    worker_code = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "from ingestion.orchestrator import MultiSourceOrchestrator\n"
        "from ingestion.readiness import (\n"
        "    _build_pinned_adapters,\n"
        "    _execute_single_run_in_process,\n"
        "    load_pinned_sources,\n"
        ")\n"
        "cfg = json.loads(sys.argv[1])\n"
        "pins = load_pinned_sources(cfg['pins_file']) if cfg['verify_pins'] else {}\n"
        "adapters = _build_pinned_adapters(\n"
        "    pins,\n"
        "    cache_root=Path(cfg['cache_dir']) if cfg['cache_dir'] else None,\n"
        "    download=cfg['download'],\n"
        "    wordnet_full_traversal=cfg['wordnet_full_traversal'],\n"
        ")\n"
        "orch = MultiSourceOrchestrator(adapters=adapters)\n"
        "r_pay, a_rep, digs = _execute_single_run_in_process(\n"
        "    orch,\n"
        "    Path(cfg['run_dir']),\n"
        "    sources=cfg['sources'],\n"
        "    limit_per_source=cfg['limit_per_source'],\n"
        "    source_limits=cfg['source_limits'],\n"
        "    download=cfg['download'],\n"
        "    force_refresh=cfg['force_refresh'],\n"
        "    generation=cfg['generation'],\n"
        "    verbose=cfg['verbose'],\n"
        ")\n"
        "result_path = Path(cfg['run_dir']) / '.worker_result.json'\n"
        "result_path.write_text(json.dumps({'run': r_pay, 'audit': a_rep, 'digests': digs}), encoding='utf-8')\n"
    )
    import os

    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    pp_prefix = f"{PIPELINE_ROOT / 'python'}:{REPO_ROOT}"
    env["PYTHONPATH"] = f"{pp_prefix}:{existing_pp}" if existing_pp else pp_prefix

    run_dir.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [sys.executable, "-c", worker_code, json.dumps(worker_cfg)],
        env=env,
        capture_output=not verbose,
        text=True,
    )
    if res.returncode != 0:
        detail = (res.stderr or res.stdout or f"exit code {res.returncode}").strip()
        raise ReadinessEvaluationError(
            f"Isolated readiness run ({generation}) failed: {detail}"
        )

    result_path = run_dir / ".worker_result.json"
    if not result_path.is_file():
        raise ReadinessEvaluationError(
            f"Isolated readiness worker failed to write result payload at {result_path}"
        )
    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    finally:
        result_path.unlink(missing_ok=True)
    return payload["run"], payload["audit"], payload["digests"]


def evaluate_readiness(
    output_dir: Union[str, Path],
    *,
    sources: Optional[Sequence[str]] = None,
    orchestrator: Optional[MultiSourceOrchestrator] = None,
    download: bool = False,
    force_refresh: bool = False,
    limit_per_source: Optional[int] = None,
    conceptnet_limit: Optional[int] = None,
    wordnet_full_traversal: bool = False,
    pins_file: Optional[Union[str, Path]] = None,
    verify_pins: bool = True,
    cache_dir: Optional[Union[str, Path]] = None,
    probes: Sequence[DomainProbe] = DEFAULT_FIVE_SOURCE_PROBES,
    strict: bool = True,
    verbose: bool = False,
) -> Dict[str, Any]:
    """Execute repeated pinned ingestion runs, audit contracts & domain probes, and emit readiness reports."""
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    pins: Dict[str, Dict[str, Any]] = {}
    if verify_pins or pins_file is not None:
        pins = load_pinned_sources(pins_file)

    source_limits: Optional[Dict[str, Optional[int]]] = (
        {"conceptnet": conceptnet_limit} if conceptnet_limit is not None else None
    )

    _alias_map = {
        "wn": "wordnet",
        "wordnet": "wordnet",
        "go": "gene_ontology",
        "gene_ontology": "gene_ontology",
        "chebi": "chebi",
        "om": "openmath",
        "openmath": "openmath",
        "cnet": "conceptnet",
        "conceptnet": "conceptnet",
    }
    normalized_sources: Optional[List[str]] = None
    if sources is not None:
        raw_toks = [str(s).strip() for s in sources if str(s).strip()]
        if "all" not in {t.lower() for t in raw_toks}:
            normalized_sources = list(dict.fromkeys(_alias_map.get(t.lower(), t) for t in raw_toks))

    run_nonce = uuid.uuid4().hex[:8]
    gen1 = f"readiness-run-1-{run_nonce}"
    gen2 = f"readiness-run-2-{run_nonce}"
    run1_dir = out_root / "run_1"
    run2_dir = out_root / "run_2"

    if orchestrator is not None:
        run1_payload, audit1, digests1 = _execute_single_run_in_process(
            orchestrator,
            run1_dir,
            sources=normalized_sources,
            limit_per_source=limit_per_source,
            source_limits=source_limits,
            download=download,
            force_refresh=force_refresh,
            generation=gen1,
            verbose=verbose,
        )
        run2_payload, audit2, digests2 = _execute_single_run_in_process(
            orchestrator,
            run2_dir,
            sources=normalized_sources,
            limit_per_source=limit_per_source,
            source_limits=source_limits,
            download=download,
            force_refresh=False,
            generation=gen2,
            verbose=verbose,
        )
        expected_sources: Sequence[str] = (
            list(normalized_sources)
            if normalized_sources is not None
            else [orchestrator._resolve_source_token(a) for a in orchestrator.adapters]
        )
    else:
        run1_payload, audit1, digests1 = _execute_single_run_isolated(
            run1_dir,
            sources=normalized_sources,
            limit_per_source=limit_per_source,
            source_limits=source_limits,
            download=download,
            force_refresh=force_refresh,
            generation=gen1,
            wordnet_full_traversal=wordnet_full_traversal,
            pins_file=pins_file,
            verify_pins=verify_pins,
            cache_dir=cache_dir,
            verbose=verbose,
        )
        run2_payload, audit2, digests2 = _execute_single_run_isolated(
            run2_dir,
            sources=normalized_sources,
            limit_per_source=limit_per_source,
            source_limits=source_limits,
            download=download,
            force_refresh=False,
            generation=gen2,
            wordnet_full_traversal=wordnet_full_traversal,
            pins_file=pins_file,
            verify_pins=verify_pins,
            cache_dir=cache_dir,
            verbose=verbose,
        )
        expected_sources = (
            list(normalized_sources)
            if normalized_sources is not None
            else list(_CANONICAL_FIVE_SOURCES)
        )

    failures: List[str] = []

    for label, audit_rep in (("run_1", audit1), ("run_2", audit2)):
        val_sec = audit_rep.get("validation", {})
        sum_sec = audit_rep.get("summary", {})
        prov_cov = audit_rep.get("provenance_coverage", {})
        if val_sec.get("status") != "PASSED":
            failures.append(f"{label} audit_snapshot validation FAILED: {val_sec.get('errors', [])[:5]}")
        if int(sum_sec.get("unresolved_references", 0)) > 0:
            failures.append(f"{label} reported unresolved_references={sum_sec.get('unresolved_references')}")
        if int(prov_cov.get("missing_or_invalid_records", 0)) > 0:
            failures.append(
                f"{label} reported incomplete provenance records={prov_cov.get('missing_or_invalid_records')}"
            )

    # Verify Run 1 == Run 2 canonical SHA-256 equality
    def _quality_cache_transition_equivalent(p1: Path, p2: Path) -> bool:
        try:
            d1 = json.loads(p1.read_text(encoding="utf-8"))
            d2 = json.loads(p2.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if not isinstance(d1, dict) or not isinstance(d2, dict):
            return False
        sl1 = d1.get("source_lineage")
        sl2 = d2.get("source_lineage")
        if not isinstance(sl1, dict) or not isinstance(sl2, dict):
            return False
        transitioned = False
        for src in set(sl1) & set(sl2):
            e1, e2 = sl1[src], sl2[src]
            if (
                isinstance(e1, dict)
                and isinstance(e2, dict)
                and e1.get("provenance_type") == "downloaded"
                and e2.get("provenance_type") == "cached"
                and e1.get("sha256_checksum") == e2.get("sha256_checksum")
                and e1.get("version") == e2.get("version")
            ):
                e1 = dict(e1)
                e1["provenance_type"] = "cached"
                sl1[src] = e1
                transitioned = True
        return transitioned and json.dumps(d1, sort_keys=True) == json.dumps(d2, sort_keys=True)

    det_files: Dict[str, Dict[str, Any]] = {}
    det_verified = True
    for name in _CANONICAL_DETERMINISM_ARTIFACTS:
        h1 = digests1.get(name, "")
        h2 = digests2.get(name, "")
        matches = bool(h1) and h1 == h2
        cache_normalized = False
        if (
            not matches
            and download
            and name == "quality_report.json"
            and bool(h1)
            and bool(h2)
        ):
            if _quality_cache_transition_equivalent(
                run1_dir / "current" / "quality_report.json",
                run2_dir / "current" / "quality_report.json",
            ):
                matches = True
                cache_normalized = True
        if not matches:
            det_verified = False
            failures.append(f"Determinism mismatch on {name}: run_1={h1[:12]} vs run_2={h2[:12]}")
        entry: Dict[str, Any] = {
            "run_1_sha256": h1,
            "run_2_sha256": h2,
            "matches": matches,
        }
        if cache_normalized:
            entry["cache_transition_normalized"] = True
        det_files[name] = entry

    lineage1 = audit1.get("source_lineage", {})
    lineage2 = audit2.get("source_lineage", {})
    for src_key in sorted(set(lineage1) | set(lineage2)):
        sha1 = lineage1.get(src_key, {}).get("sha256_checksum", "")
        sha2 = lineage2.get(src_key, {}).get("sha256_checksum", "")
        ver1 = lineage1.get(src_key, {}).get("version", "")
        ver2 = lineage2.get(src_key, {}).get("version", "")
        if sha1 != sha2 or ver1 != ver2:
            failures.append(
                f"Source artifact drifted between Run 1 and Run 2 for '{src_key}': "
                f"run1={ver1}/{sha1[:12]} vs run2={ver2}/{sha2[:12]}"
            )

    pin_verification, pin_errors1 = _verify_pinned_lineage(
        lineage1,
        pins,
        expected_sources=expected_sources,
        source_counts=run1_payload.get("source_counts", {}),
        download=download,
        enforce_hashes=verify_pins,
    )
    _, pin_errors2 = _verify_pinned_lineage(
        lineage2,
        pins,
        expected_sources=expected_sources,
        source_counts=run2_payload.get("source_counts", {}),
        download=download,
        enforce_hashes=verify_pins,
    )
    for err in pin_errors1 + [e for e in pin_errors2 if e not in pin_errors1]:
        failures.append(err)

    domain_checks = evaluate_domain_probes(run1_dir / "current" / "canonical_records.jsonl", probes=probes)
    if not domain_checks["all_passed"]:
        missing_probes = [chk["probe_id"] for chk in domain_checks["checks"] if not chk["passed"]]
        failures.append(f"Failed domain/cross-perspective probes: {', '.join(missing_probes)}")

    if any(p.probe_id == "biology_go_cross_perspective_membrane" for p in probes):
        cp_map = audit1.get("cross_perspective_mappings", {})
        pairs = cp_map.get("pairs", {}) if isinstance(cp_map, dict) else {}
        if (
            int(cp_map.get("cross_perspective_count", 0)) <= 0
            or int(pairs.get("structural_composition->spatial_context", 0)) <= 0
        ):
            failures.append(
                "Cross-perspective validation missing genuine structural_composition->spatial_context mapping"
            )

    required_probe_ids = {p.probe_id for p in DEFAULT_FIVE_SOURCE_PROBES}
    actual_probe_ids = {p.probe_id for p in probes}
    has_required_probes = required_probe_ids.issubset(actual_probe_ids) and bool(domain_checks["all_passed"])
    is_five_canonical_sources = set(expected_sources) == set(_CANONICAL_FIVE_SOURCES)
    is_unbounded = (
        (limit_per_source is None)
        and (conceptnet_limit is None)
        and bool(wordnet_full_traversal)
    )
    pins_verified = bool(verify_pins) and not bool(pin_verification.get("pin_mismatch_detected", True))
    full_scale_eligible = (
        bool(download)
        and is_five_canonical_sources
        and is_unbounded
        and has_required_probes
        and pins_verified
    )

    if not download:
        mode = "fixture_baseline"
    elif limit_per_source is not None or conceptnet_limit is not None:
        mode = "bounded_production"
    elif full_scale_eligible:
        mode = "full_scale_production"
    else:
        mode = "partial_production"

    status = "PASSED" if not failures else "FAILED"
    integration_ready = (status == "PASSED") and full_scale_eligible and bool(det_verified)
    report: Dict[str, Any] = {
        "report_version": READINESS_REPORT_VERSION,
        "contract_version": CONTRACT_VERSION,
        "status": status,
        "integration_ready": integration_ready,
        "mode": mode,
        "scope": {
            "download": bool(download),
            "five_canonical_sources": is_five_canonical_sources,
            "unbounded": limit_per_source is None and conceptnet_limit is None,
            "wordnet_full_traversal": bool(wordnet_full_traversal),
            "required_probes": has_required_probes,
            "pins_verified": pins_verified,
            "deterministic": bool(det_verified),
        },
        "runs": {
            "run_1": run1_payload,
            "run_2": run2_payload,
        },
        "determinism": {
            "verified": det_verified,
            "files": det_files,
        },
        "source_lineage": lineage1,
        "pin_verification": pin_verification,
        "domain_checks": domain_checks,
        "limitations": list(_READINESS_LIMITATIONS),
        "failures": failures,
    }

    report_json_path = out_root / "readiness_report.json"
    report_md_path = out_root / "readiness_report.md"
    report_json_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    report_md_path.write_text(_format_summary_markdown(report), encoding="utf-8")

    if strict and status != "PASSED":
        raise ReadinessEvaluationError("; ".join(failures[:10]))

    return report
