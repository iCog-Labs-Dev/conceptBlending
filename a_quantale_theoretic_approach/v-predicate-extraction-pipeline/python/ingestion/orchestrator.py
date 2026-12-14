"""Multi-Source Knowledge Ingestion Orchestrator for Conceptual Blending AtomSpaces."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Union,
    cast,
)
import uuid

from .base_adapter import BaseSourceAdapter
from .chebi_adapter import ChebiAdapter
from .conceptnet_adapter import ConceptNetAdapter
from .go_adapter import GeneOntologyAdapter
from .models import KnowledgeSource
from .openmath_adapter import OpenMathAdapter
from .quality import (
    QUALITY_REPORT_VERSION,
    StreamingQualityValidator,
    audit_snapshot as audit_snapshot_dir,
)
from .sinks import BaseSink, JsonlFileSink, MettaFileSink
from .wordnet_adapter import WordNetAdapter
from v_predicate_contract import (
    CONTRACT_VERSION,
    ContractValidationError,
    FactKind,
)

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)
_GENERATION_NAME = re.compile(r"^[A-Za-z0-9._-]+$")

_CASL_KINDS = frozenset(
    {
        FactKind.SORT,
        FactKind.OPERATION,
        FactKind.OPERATION_SIGNATURE,
        FactKind.PREDICATE,
        FactKind.PREDICATE_SIGNATURE,
        FactKind.AXIOM,
        FactKind.PERSPECTIVE_DEFINITION,
        FactKind.SUBPERSPECTIVE,
        FactKind.PERSPECTIVE_MATCH,
    }
)
_PW_KINDS = frozenset(
    {
        FactKind.PROPERTY,
        FactKind.PROPERTY_WORLD,
        FactKind.PERSPECTIVE_MATCH,
    }
)


def _file_sha256(path: Path) -> str:
    """Compute SHA-256 checksum of a file."""
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _fsync_file(path: Path) -> None:
    """Flush OS page cache for a regular file to disk."""
    with path.open("rb") as f:
        os.fsync(f.fileno())


def _fsync_dir(path: Path) -> None:
    """Flush directory entry metadata (renames, symlinks, creations) to disk."""
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _validate_generation_name(generation: str) -> str:
    """Ensure generation identifier is a safe single path component."""
    if (
        not generation
        or generation in {".", ".."}
        or not _GENERATION_NAME.fullmatch(generation)
    ):
        raise ValueError(f"unsafe snapshot generation name: {generation!r}")
    return generation


def _make_generation_id() -> str:
    """Generate a unique timestamped generation identifier."""
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    nonce = uuid.uuid4().hex[:8]
    return f"gen-{ts}-{nonce}"


def _atomic_switch_pointer(target_dir: Path, generation: str) -> Path:
    """Atomically point <target_dir>/current -> generations/<generation> via os.replace."""
    _validate_generation_name(generation)
    rel_target = os.path.join("generations", generation)
    tmp_link = target_dir / f".current.tmp-{os.getpid()}-{uuid.uuid4().hex[:6]}"
    current_link = target_dir / "current"
    os.symlink(rel_target, tmp_link)
    try:
        os.replace(tmp_link, current_link)
    except Exception:
        tmp_link.unlink(missing_ok=True)
        raise
    _fsync_dir(target_dir)
    return current_link


class StreamingRecordValidator(StreamingQualityValidator):
    """Backward-compatible alias of StreamingQualityValidator with strict_unique=True default."""

    def __init__(
        self,
        db_path: Optional[Union[str, Path]] = None,
        batch_size: int = 5000,
        strict_unique: bool = True,
        raise_on_error: bool = True,
    ) -> None:
        super().__init__(
            db_path=db_path,
            batch_size=batch_size,
            strict_unique=strict_unique,
            raise_on_error=raise_on_error,
        )


@dataclass
class IngestionSummary:
    """Consolidated summary of an ingestion run across all sources."""

    total_raw_records: int
    total_normalized_records: int
    total_casl_facts: int
    total_property_world_facts: int
    total_jsonl_facts: int = 0
    source_summaries: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    output_files: List[Path] = field(default_factory=list)
    manifest_path: Optional[Path] = None
    generation: str = ""
    generation_dir: Optional[Path] = None
    current_dir: Optional[Path] = None
    quality_report_path: Optional[Path] = None
    quality_summary: Dict[str, Any] = field(default_factory=dict)


class MultiSourceOrchestrator:
    """Coordinates streaming ingestion across multi-source knowledge adapters into AtomSpace sinks."""

    def __init__(
        self,
        adapters: Optional[List[BaseSourceAdapter]] = None,
        sinks: Optional[List[BaseSink]] = None,
    ) -> None:
        if adapters is not None:
            self.adapters = list(adapters)
        else:
            self.adapters = [
                WordNetAdapter(),
                GeneOntologyAdapter(),
                ChebiAdapter(),
                OpenMathAdapter(),
                ConceptNetAdapter(),
            ]
        self.sinks = list(sinks) if sinks is not None else []

    @staticmethod
    def validate_generation(
        output_dir: Union[str, Path],
        generation: str,
    ) -> Dict[str, Any]:
        """Validate manifest metadata, file existence, byte sizes, and SHA-256 digests for a generation."""
        _validate_generation_name(generation)
        target_dir = Path(output_dir).resolve()
        gen_dir = (target_dir / "generations" / generation).resolve()
        if not gen_dir.is_dir():
            raise FileNotFoundError(f"Generation directory not found: {gen_dir}")

        manifest_path = gen_dir / "run_manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"Generation manifest missing: {manifest_path}")

        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            raise ContractValidationError(
                f"Corrupt run_manifest.json in generation {generation}: {err}"
            ) from err

        if not isinstance(manifest, dict):
            raise ContractValidationError(
                f"Invalid manifest payload in generation {generation}"
            )
        if manifest.get("contract_version") != CONTRACT_VERSION:
            raise ContractValidationError(
                f"Incompatible contract_version in generation {generation}: "
                f"{manifest.get('contract_version')!r}"
            )
        if manifest.get("generation") != generation:
            raise ContractValidationError(
                f"Manifest generation mismatch: expected {generation!r}, "
                f"got {manifest.get('generation')!r}"
            )
        validation = manifest.get("validation")
        if not isinstance(validation, dict) or validation.get("status") != "PASSED":
            raise ContractValidationError(
                f"Generation {generation} did not pass validation"
            )

        output_files = manifest.get("output_files")
        if not isinstance(output_files, list) or not output_files:
            raise ContractValidationError(
                f"Generation {generation} manifest declares no output_files"
            )

        for entry in output_files:
            if not isinstance(entry, dict):
                raise ContractValidationError(
                    f"Malformed output_files entry in generation {generation}"
                )
            filename = entry.get("filename")
            expected_size = entry.get("size_bytes")
            expected_sha = entry.get("sha256")
            if (
                not isinstance(filename, str)
                or not filename
                or Path(filename).name != filename
            ):
                raise ContractValidationError(
                    f"Invalid output filename in generation {generation}: {filename!r}"
                )
            if not isinstance(expected_size, int) or expected_size < 0:
                raise ContractValidationError(
                    f"Invalid size_bytes for {filename} in generation {generation}"
                )
            if not isinstance(expected_sha, str) or len(expected_sha) != 64:
                raise ContractValidationError(
                    f"Invalid sha256 digest for {filename} in generation {generation}"
                )

            file_path = gen_dir / filename
            if file_path.is_symlink():
                resolved_target = file_path.resolve()
                if resolved_target.parent != gen_dir:
                    raise ContractValidationError(
                        f"Symlink {filename} escapes generation directory {generation}"
                    )
            if not file_path.is_file():
                raise ContractValidationError(
                    f"Missing published file {filename} in generation {generation}"
                )

            actual_size = file_path.stat().st_size
            if actual_size != expected_size:
                raise ContractValidationError(
                    f"Size mismatch for {filename} in generation {generation}: "
                    f"expected {expected_size}, got {actual_size}"
                )
            actual_sha = _file_sha256(file_path)
            if actual_sha != expected_sha:
                raise ContractValidationError(
                    f"SHA-256 mismatch for {filename} in generation {generation}"
                )

            if filename == "quality_report.json":
                try:
                    qr_payload = json.loads(file_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as err:
                    raise ContractValidationError(
                        f"Corrupt quality_report.json in generation {generation}: {err}"
                    ) from err
                if (
                    not isinstance(qr_payload, dict)
                    or qr_payload.get("report_version") != QUALITY_REPORT_VERSION
                    or not isinstance(qr_payload.get("validation"), dict)
                    or qr_payload["validation"].get("status") != "PASSED"
                ):
                    raise ContractValidationError(
                        f"Invalid quality_report.json in generation {generation}"
                    )

        return manifest

    def audit_snapshot(
        self,
        snapshot_dir: Union[str, Path],
        *,
        sources: Optional[List[Union[KnowledgeSource, str]]] = None,
        download: bool = False,
        force_refresh: bool = False,
        strict: bool = True,
        expected_artifacts: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Audit a published snapshot against contract invariants and active source artifacts."""
        resolved_expected = dict(expected_artifacts) if expected_artifacts is not None else {}
        if expected_artifacts is None:
            for adapter in self._filter_adapters(sources):
                src_key = self._resolve_source_token(adapter)
                if hasattr(adapter, "fetch_artifact") and callable(getattr(adapter, "fetch_artifact")):
                    try:
                        resolved_expected[src_key] = adapter.fetch_artifact(
                            download=download,
                            force_refresh=force_refresh,
                        )
                    except NotImplementedError:
                        continue
        return audit_snapshot_dir(
            snapshot_dir,
            expected_artifacts=resolved_expected or None,
            strict=strict,
        )

    @staticmethod
    def switch_generation(
        output_dir: Union[str, Path],
        generation: str,
    ) -> Path:
        """Validate an immutable generation and atomically switch <output_dir>/current to it."""
        MultiSourceOrchestrator.validate_generation(output_dir, generation)
        target_dir = Path(output_dir).resolve()
        return _atomic_switch_pointer(target_dir, generation)

    rollback_generation = switch_generation

    def _resolve_source_token(self, adapter: BaseSourceAdapter) -> str:
        """Derive standard source key string for filtering and manifest generation."""
        if hasattr(adapter, "source_name") and adapter.source_name:
            return adapter.source_name
        if hasattr(adapter, "source_type") and adapter.source_type:
            st = adapter.source_type
            return st.value if hasattr(st, "value") else str(st).lower()
        return adapter.__class__.__name__.lower()

    def _filter_adapters(
        self,
        sources: Optional[List[Union[KnowledgeSource, str]]],
    ) -> List[BaseSourceAdapter]:
        """Select active adapters matching requested source filters."""
        if not sources:
            return list(self.adapters)

        source_filter_keys = set()
        for s in sources:
            val = getattr(s, "value", None)
            if isinstance(val, str):
                source_filter_keys.add(val.lower())
            else:
                tok = str(s).strip().lower()
                if tok in {"go", "gene_ontology"}:
                    source_filter_keys.add("gene_ontology")
                elif tok in {"wn", "wordnet"}:
                    source_filter_keys.add("wordnet")
                elif tok in {"om", "openmath"}:
                    source_filter_keys.add("openmath")
                else:
                    source_filter_keys.add(tok)

        return [
            a
            for a in self.adapters
            if self._resolve_source_token(a) in source_filter_keys
            or (hasattr(a, "source_type") and a.source_type in sources)
        ]

    @staticmethod
    def _create_intra_generation_aliases(
        payload_dir: Path,
        output_format: str,
    ) -> None:
        """Create explicit relative symlink aliases inside payload_dir."""
        if output_format in {"all", "jsonl"} and (payload_dir / "canonical_records.jsonl").exists():
            os.symlink("canonical_records.jsonl", payload_dir / "canonical_facts.jsonl")
        if output_format in {"all", "metta"}:
            if (payload_dir / "V_CASL_Facts.metta").exists():
                os.symlink("V_CASL_Facts.metta", payload_dir / "AlgebraicSpecificationKB.metta")
            if (payload_dir / "V_PropertyWorldKB.metta").exists():
                os.symlink("V_PropertyWorldKB.metta", payload_dir / "PropertyWorldKB.metta")

    def run_ingestion(
        self,
        sources: Optional[List[Union[KnowledgeSource, str]]] = None,
        limit_per_source: Optional[int] = None,
        download: bool = False,
        output_dir: Optional[Path] = None,
        verbose: bool = False,
        force_refresh: bool = False,
        output_format: str = "all",
        dry_run: bool = False,
        generation: Optional[str] = None,
        source_limits: Optional[Mapping[str, Optional[int]]] = None,
    ) -> IngestionSummary:
        """Execute clean-slate streaming ingestion and atomic versioned generation publication."""
        valid_formats = {"all", "metta", "jsonl"}
        if output_format not in valid_formats:
            raise ValueError(
                f"Unknown output_format '{output_format}'. Valid options: {sorted(valid_formats)}"
            )

        target_dir = Path(output_dir or (PIPELINE_ROOT / "data" / "generated")).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)
        generations_dir = target_dir / "generations"

        if generation is not None:
            gen_id = _validate_generation_name(generation)
            if (generations_dir / gen_id).exists():
                raise FileExistsError(f"Snapshot generation already exists: {gen_id}")
        else:
            gen_id = _make_generation_id()
            while (generations_dir / gen_id).exists():
                gen_id = _make_generation_id()

        work_dir = target_dir / f".work-{gen_id}-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        db_path = work_dir / "index.sqlite"
        payload_dir = work_dir / "payload"
        payload_dir.mkdir(parents=True, exist_ok=True)

        payload_jsonl_path = payload_dir / "canonical_records.jsonl"
        payload_casl_path = payload_dir / "V_CASL_Facts.metta"
        payload_pw_path = payload_dir / "V_PropertyWorldKB.metta"

        jsonl_sink: Optional[JsonlFileSink] = None
        casl_sink: Optional[MettaFileSink] = None
        pw_sink: Optional[MettaFileSink] = None

        if output_format in {"all", "jsonl"}:
            jsonl_sink = JsonlFileSink(payload_jsonl_path, deduplicate=False)
        if output_format in {"all", "metta"}:
            casl_sink = MettaFileSink(payload_casl_path, deduplicate=False)
            pw_sink = MettaFileSink(payload_pw_path, deduplicate=False)

        active_adapters = self._filter_adapters(sources)

        total_raw = 0
        total_normalized = 0
        total_casl = 0
        total_pw = 0
        total_jsonl = 0
        total_facts_streamed = 0
        source_summaries: Dict[str, Dict[str, Any]] = {}
        source_lineage: Dict[str, Dict[str, Any]] = {}
        validator = StreamingRecordValidator(db_path=db_path, strict_unique=False)

        try:
            for adapter in active_adapters:
                src_key = self._resolve_source_token(adapter)
                if verbose:
                    print(f"[Orchestrator] Processing knowledge source: {src_key}")

                if hasattr(adapter, "fetch_artifact") and callable(getattr(adapter, "fetch_artifact")):
                    try:
                        artifact = adapter.fetch_artifact(download=download, force_refresh=force_refresh)
                        resolved_file = artifact.local_path
                        prov_label = (
                            artifact.provenance_type.value.upper()
                            if hasattr(artifact.provenance_type, "value")
                            else str(artifact.provenance_type).upper()
                        )
                        logger.info(
                            "[Acquisition] %s -> %s (SHA-256: %s..., bytes: %d)",
                            src_key,
                            prov_label,
                            artifact.sha256_checksum[:12],
                            artifact.byte_size,
                        )
                        if verbose:
                            print(
                                f"[Acquisition] {src_key} -> {prov_label} "
                                f"(SHA-256: {artifact.sha256_checksum[:12]}..., bytes: {artifact.byte_size})"
                            )
                    except NotImplementedError:
                        resolved_file = adapter.fetch(download=download)
                else:
                    resolved_file = adapter.fetch(download=download)

                src_raw = 0
                src_norm = 0
                src_casl = 0
                src_pw = 0
                src_jsonl = 0
                src_facts_count = 0
                effective_limit = (
                    source_limits.get(src_key, limit_per_source)
                    if source_limits is not None
                    else limit_per_source
                )

                supports_canonical_stream = (
                    type(adapter).stream_facts is not BaseSourceAdapter.stream_facts
                )
                if supports_canonical_stream:
                    for fact in adapter.stream_facts(limit=effective_limit):
                        src_raw += 1
                        total_raw += 1
                        if not validator.validate_record(fact, expected_source=src_key):
                            continue

                        src_norm += 1
                        src_facts_count += 1
                        total_normalized += 1
                        total_facts_streamed += 1

                        if jsonl_sink is not None and jsonl_sink.write_fact(fact):
                            src_jsonl += 1
                            total_jsonl += 1

                        kind = getattr(fact, "kind", None)
                        if casl_sink is not None and kind in _CASL_KINDS:
                            if casl_sink.write_fact(fact):
                                src_casl += 1
                                total_casl += 1

                        if pw_sink is not None and kind in _PW_KINDS:
                            if pw_sink.write_fact(fact):
                                src_pw += 1
                                total_pw += 1

                        for s in self.sinks:
                            s.write_fact(fact)
                else:
                    normalize_record = getattr(adapter, "normalize_record", None)
                    transform_to_casl = getattr(adapter, "transform_to_casl", None)
                    transform_to_property_world = getattr(
                        adapter, "transform_to_property_world", None
                    )
                    if (
                        not callable(normalize_record)
                        or not callable(transform_to_casl)
                        or not callable(transform_to_property_world)
                    ):
                        raise TypeError(
                            f"{adapter.__class__.__name__} implements neither canonical "
                            "stream_facts() nor the complete legacy transformation hooks"
                        )

                    normalize = cast(Callable[[Any], Any], normalize_record)
                    casl_transform = cast(
                        Callable[[Any], Iterable[Any]], transform_to_casl
                    )
                    property_world_transform = cast(
                        Callable[[Any], Iterable[Any]], transform_to_property_world
                    )

                    for raw in adapter.extract_raw_records(limit=effective_limit):
                        src_raw += 1
                        total_raw += 1
                        norm = normalize(raw)
                        if not norm:
                            continue
                        src_norm += 1
                        total_normalized += 1

                        for sink in self.sinks:
                            register_record = getattr(sink, "register_atomspace_record", None)
                            if callable(register_record):
                                register_record(norm)

                        for fact in casl_transform(norm):
                            if not validator.validate_record(fact, expected_source=src_key):
                                continue
                            src_facts_count += 1
                            total_facts_streamed += 1
                            if jsonl_sink is not None and jsonl_sink.write_fact(fact):
                                src_jsonl += 1
                                total_jsonl += 1
                            if casl_sink is not None and casl_sink.write_fact(fact):
                                src_casl += 1
                                total_casl += 1
                            for s in self.sinks:
                                s.write_fact(fact)

                        for fact in property_world_transform(norm):
                            if not validator.validate_record(fact, expected_source=src_key):
                                continue
                            src_facts_count += 1
                            total_facts_streamed += 1
                            if jsonl_sink is not None and jsonl_sink.write_fact(fact):
                                src_jsonl += 1
                                total_jsonl += 1
                            if pw_sink is not None and pw_sink.write_fact(fact):
                                src_pw += 1
                                total_pw += 1
                            for s in self.sinks:
                                s.write_fact(fact)

                last_art = getattr(adapter, "last_artifact", None)
                version = (
                    last_art.source_version
                    if last_art is not None and getattr(last_art, "source_version", "")
                    else getattr(adapter, "version", "unknown")
                )
                license_str = (
                    last_art.license
                    if last_art is not None and getattr(last_art, "license", "")
                    else getattr(adapter, "license", "unknown")
                )
                uri = (
                    last_art.source_uri
                    if last_art is not None and getattr(last_art, "source_uri", "")
                    else getattr(adapter, "source_uri", str(resolved_file))
                )
                art_dict = (
                    last_art.to_dict()
                    if last_art is not None and hasattr(last_art, "to_dict")
                    else None
                )
                prov_type = (
                    last_art.provenance_type.value
                    if last_art is not None and hasattr(last_art.provenance_type, "value")
                    else ("fixture" if last_art is None else str(last_art.provenance_type))
                )
                source_lineage[src_key] = {
                    "source_name": src_key,
                    "version": version,
                    "license": license_str,
                    "uri": uri,
                    "provenance_type": prov_type,
                    "sha256_checksum": last_art.sha256_checksum if last_art is not None else "",
                    "byte_size": int(last_art.byte_size) if last_art is not None else 0,
                }

                source_summaries[src_key] = {
                    "source_name": src_key,
                    "version": version,
                    "license": license_str,
                    "uri": uri,
                    "artifact": art_dict,
                    "facts_emitted": (
                        src_facts_count
                        if supports_canonical_stream
                        else (src_facts_count if src_facts_count else src_raw)
                    ),
                    "casl_facts": src_casl,
                    "property_world_facts": src_pw,
                    "jsonl_facts": src_jsonl,
                    "raw_records": src_raw,
                    "normalized_records": src_norm,
                }

                if verbose:
                    print(
                        f"[Orchestrator] {src_key} complete: "
                        f"{src_raw} raw, {src_casl} CASL, {src_pw} PW, {src_jsonl} JSONL facts"
                    )

            for sink in (jsonl_sink, casl_sink, pw_sink):
                if sink is not None:
                    sink.close()
            for s in self.sinks:
                s.flush()

            if jsonl_sink is not None and not payload_jsonl_path.exists():
                payload_jsonl_path.touch()

            validator.finalize_validation()
            quality_report = validator.build_quality_report(source_lineage=source_lineage)
            quality_summary = dict(quality_report["summary"])
            validator.close()

            if dry_run:
                return IngestionSummary(
                    total_raw_records=total_raw,
                    total_normalized_records=total_normalized,
                    total_casl_facts=total_casl,
                    total_property_world_facts=total_pw,
                    total_jsonl_facts=total_jsonl,
                    source_summaries=source_summaries,
                    output_files=[],
                    manifest_path=None,
                    generation=gen_id,
                    generation_dir=None,
                    current_dir=None,
                    quality_report_path=None,
                    quality_summary=quality_summary,
                )

            self._create_intra_generation_aliases(payload_dir, output_format)

            payload_quality_path = payload_dir / "quality_report.json"
            payload_quality_path.write_text(
                json.dumps(quality_report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

            for real_path in (
                payload_jsonl_path,
                payload_casl_path,
                payload_pw_path,
                payload_quality_path,
            ):
                if real_path.exists() and not real_path.is_symlink():
                    _fsync_file(real_path)

            final_gen_dir = generations_dir / gen_id
            current_link = target_dir / "current"

            candidates: List[str] = []
            if output_format in {"all", "jsonl"}:
                candidates.extend(["canonical_records.jsonl", "canonical_facts.jsonl"])
            if output_format in {"all", "metta"}:
                candidates.extend(
                    [
                        "V_CASL_Facts.metta",
                        "V_PropertyWorldKB.metta",
                        "AlgebraicSpecificationKB.metta",
                        "PropertyWorldKB.metta",
                    ]
                )
            candidates.append("quality_report.json")

            output_files_meta: List[Dict[str, Any]] = []
            published_output_paths: List[Path] = []
            for filename in candidates:
                p_path = payload_dir / filename
                if p_path.exists():
                    output_files_meta.append(
                        {
                            "filename": filename,
                            "path": str(final_gen_dir / filename),
                            "size_bytes": p_path.stat().st_size,
                            "sha256": _file_sha256(p_path),
                        }
                    )
                    published_output_paths.append(final_gen_dir / filename)

            manifest_data = {
                "contract_version": CONTRACT_VERSION,
                "pipeline_version": "1.0.0",
                "generation": gen_id,
                "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                "validation": {
                    "status": "PASSED",
                    "error_count": 0,
                },
                "summary": {
                    "total_facts_emitted": total_facts_streamed,
                    "total_casl_facts": total_casl,
                    "total_property_world_facts": total_pw,
                    "total_jsonl_facts": total_jsonl,
                    "sources_count": len(active_adapters),
                },
                "quality_summary": quality_summary,
                "sources": source_summaries,
                "output_files": output_files_meta,
            }

            payload_manifest_path = payload_dir / "run_manifest.json"
            payload_manifest_path.write_text(
                json.dumps(manifest_data, indent=2),
                encoding="utf-8",
            )
            _fsync_file(payload_manifest_path)
            _fsync_dir(payload_dir)

            generations_dir.mkdir(parents=True, exist_ok=True)
            _fsync_dir(target_dir)
            if final_gen_dir.exists():
                raise FileExistsError(f"Snapshot generation already exists: {gen_id}")
            payload_dir.replace(final_gen_dir)
            _fsync_dir(generations_dir)

            try:
                _atomic_switch_pointer(target_dir, gen_id)
            except Exception:
                shutil.rmtree(final_gen_dir, ignore_errors=True)
                raise

            final_manifest_path = final_gen_dir / "run_manifest.json"
            final_quality_path = final_gen_dir / "quality_report.json"

        finally:
            for sink in (jsonl_sink, casl_sink, pw_sink):
                if sink is not None:
                    try:
                        sink.close()
                    except Exception:
                        pass
            validator.close()
            shutil.rmtree(work_dir, ignore_errors=True)

        return IngestionSummary(
            total_raw_records=total_raw,
            total_normalized_records=total_normalized,
            total_casl_facts=total_casl,
            total_property_world_facts=total_pw,
            total_jsonl_facts=total_jsonl,
            source_summaries=source_summaries,
            output_files=published_output_paths,
            manifest_path=final_manifest_path,
            generation=gen_id,
            generation_dir=final_gen_dir,
            current_dir=current_link,
            quality_report_path=final_quality_path,
            quality_summary=quality_summary,
        )
