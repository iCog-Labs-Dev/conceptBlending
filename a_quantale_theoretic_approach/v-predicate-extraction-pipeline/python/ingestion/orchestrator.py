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
import sqlite3
import tempfile
from typing import (
    Any,
    Callable,
    Dict,
    Iterable,
    List,
    Optional,
    Tuple,
    Union,
    cast,
)
import uuid
import weakref

from .base_adapter import BaseSourceAdapter
from .chebi_adapter import ChebiAdapter
from .conceptnet_adapter import ConceptNetAdapter
from .go_adapter import GeneOntologyAdapter
from .models import KnowledgeSource
from .openmath_adapter import OpenMathAdapter
from .sinks import BaseSink, JsonlFileSink, MettaFileSink
from .wordnet_adapter import WordNetAdapter
from v_predicate_contract import (
    CONTRACT_VERSION,
    ContractValidationError,
    FactKind,
    OperationFact,
    OperationSignatureFact,
    PredicateFact,
    PredicateSignatureFact,
    PropertyFact,
    PropertyWorldFact,
)

PIPELINE_ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)
_SYMBOL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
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


def _cleanup_validator_resources(
    conn: sqlite3.Connection,
    temp_dir: Optional[tempfile.TemporaryDirectory[str]],
) -> None:
    """Release SQLite handle and delete owned temp dir without holding self reference."""
    try:
        conn.close()
    except sqlite3.Error:
        pass
    if temp_dir is not None:
        try:
            temp_dir.cleanup()
        except OSError:
            pass


class StreamingRecordValidator:
    """Bounded-RAM disk-backed SQLite streaming validator (cache_size = -4096 / 4 MiB cap).

    Eliminates both FactRecord lists (HE-09) and O(N) Python index sets/dicts (HE-13).
    """

    def __init__(
        self,
        db_path: Optional[Union[str, Path]] = None,
        batch_size: int = 5000,
    ) -> None:
        self._temp_dir: Optional[tempfile.TemporaryDirectory[str]] = None
        if db_path is None:
            self._temp_dir = tempfile.TemporaryDirectory(prefix=".validator-")
            resolved_db = Path(self._temp_dir.name) / "index.sqlite"
        else:
            resolved_db = Path(db_path)
            resolved_db.parent.mkdir(parents=True, exist_ok=True)

        self._db_path = resolved_db
        self._batch_size = max(1, batch_size)
        self._in_tx = False
        self._pending_ops = 0
        self._closed = False

        self._conn = sqlite3.connect(str(self._db_path), isolation_level=None)
        self._conn.execute("PRAGMA journal_mode = OFF")
        self._conn.execute("PRAGMA synchronous = OFF")
        self._conn.execute("PRAGMA temp_store = FILE")
        self._conn.execute("PRAGMA cache_size = -4096")
        self._conn.execute("PRAGMA locking_mode = EXCLUSIVE")

        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_evidence (evidence_id TEXT PRIMARY KEY)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS op_edges (edge_id TEXT PRIMARY KEY)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS pred_edges (edge_id TEXT PRIMARY KEY)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS prop_decls ("
            "property_id TEXT PRIMARY KEY, "
            "concept TEXT NOT NULL, "
            "perspective TEXT NOT NULL, "
            "property_name TEXT NOT NULL)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS pending_op_sigs ("
            "evidence_id TEXT NOT NULL, edge_id TEXT NOT NULL)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS pending_pred_sigs ("
            "evidence_id TEXT NOT NULL, edge_id TEXT NOT NULL)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS pending_pw_refs ("
            "evidence_id TEXT NOT NULL, property_id TEXT NOT NULL)"
        )

        self._finalizer = weakref.finalize(
            self,
            _cleanup_validator_resources,
            self._conn,
            self._temp_dir,
        )

    def _begin_if_needed(self) -> None:
        if not self._in_tx:
            self._conn.execute("BEGIN")
            self._in_tx = True

    def _commit_if_needed(self, force: bool = False) -> None:
        if self._in_tx and (force or self._pending_ops >= self._batch_size):
            self._conn.execute("COMMIT")
            self._in_tx = False
            self._pending_ops = 0

    def validate_record(self, record: Any) -> None:
        """Validate a single record's schema and register identifiers in SQLite on-the-fly."""
        if self._closed:
            raise RuntimeError("StreamingRecordValidator is closed")
        self._begin_if_needed()

        if hasattr(record, "evidence_id"):
            ev_id = getattr(record, "evidence_id")
            if not isinstance(ev_id, str):
                raise ContractValidationError(
                    f"evidence_id must be a string, received {ev_id!r}"
                )
            if not _SYMBOL.fullmatch(ev_id):
                raise ContractValidationError(
                    f"evidence_id must be a canonical MeTTa symbol, received {ev_id!r}"
                )
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO seen_evidence(evidence_id) VALUES (?)",
                (ev_id,),
            )
            inserted = cur.rowcount == 1
            cur.close()
            if not inserted:
                raise ContractValidationError(f"duplicate evidence_id: {ev_id}")

        kind = getattr(record, "kind", None)
        edge_id = getattr(record, "edge_id", None)
        edge_id_str = str(edge_id) if edge_id is not None else None

        if kind == FactKind.OPERATION or isinstance(record, OperationFact):
            if edge_id_str:
                self._conn.execute(
                    "INSERT OR IGNORE INTO op_edges(edge_id) VALUES (?)",
                    (edge_id_str,),
                )
        elif kind == FactKind.OPERATION_SIGNATURE or isinstance(record, OperationSignatureFact):
            if edge_id_str and hasattr(record, "evidence_id"):
                self._conn.execute(
                    "INSERT INTO pending_op_sigs(evidence_id, edge_id) VALUES (?, ?)",
                    (str(record.evidence_id), edge_id_str),
                )
        elif kind == FactKind.PREDICATE or isinstance(record, PredicateFact):
            if edge_id_str:
                self._conn.execute(
                    "INSERT OR IGNORE INTO pred_edges(edge_id) VALUES (?)",
                    (edge_id_str,),
                )
        elif kind == FactKind.PREDICATE_SIGNATURE or isinstance(record, PredicateSignatureFact):
            if edge_id_str and hasattr(record, "evidence_id"):
                self._conn.execute(
                    "INSERT INTO pending_pred_sigs(evidence_id, edge_id) VALUES (?, ?)",
                    (str(record.evidence_id), edge_id_str),
                )
        elif kind == FactKind.PROPERTY or isinstance(record, PropertyFact):
            prop_id = getattr(record, "property_id", None)
            concept = str(getattr(record, "concept", ""))
            persp = getattr(record, "perspective", "")
            persp_str = str(getattr(persp, "value", persp))
            prop_name = str(getattr(record, "property_name", ""))
            if prop_id:
                prop_id_str = str(prop_id)
                cur = self._conn.execute(
                    "SELECT concept, perspective, property_name "
                    "FROM prop_decls WHERE property_id = ?",
                    (prop_id_str,),
                )
                prev = cur.fetchone()
                cur.close()
                if prev is not None:
                    if prev != (concept, persp_str, prop_name):
                        raise ContractValidationError(
                            f"conflicting property declaration: {prop_id_str}"
                        )
                else:
                    self._conn.execute(
                        "INSERT INTO prop_decls("
                        "property_id, concept, perspective, property_name) "
                        "VALUES (?, ?, ?, ?)",
                        (prop_id_str, concept, persp_str, prop_name),
                    )
        elif kind == FactKind.PROPERTY_WORLD or isinstance(record, PropertyWorldFact):
            prop_id = getattr(record, "property_id", None)
            if prop_id and hasattr(record, "evidence_id"):
                self._conn.execute(
                    "INSERT INTO pending_pw_refs(evidence_id, property_id) VALUES (?, ?)",
                    (str(record.evidence_id), str(prop_id)),
                )

        self._pending_ops += 1
        self._commit_if_needed()

    def finalize_validation(self) -> None:
        """Execute bounded SQL LEFT JOIN cross-reference checks across streamed edges/properties."""
        if self._closed:
            raise RuntimeError("StreamingRecordValidator is closed")
        self._commit_if_needed(force=True)

        checks: Tuple[Tuple[str, str], ...] = (
            (
                "SELECT p.edge_id FROM pending_op_sigs p "
                "LEFT JOIN op_edges e ON p.edge_id = e.edge_id "
                "WHERE e.edge_id IS NULL LIMIT 20",
                "operation signature references missing edge",
            ),
            (
                "SELECT p.edge_id FROM pending_pred_sigs p "
                "LEFT JOIN pred_edges e ON p.edge_id = e.edge_id "
                "WHERE e.edge_id IS NULL LIMIT 20",
                "predicate signature references missing edge",
            ),
            (
                "SELECT p.property_id FROM pending_pw_refs p "
                "LEFT JOIN prop_decls d ON p.property_id = d.property_id "
                "WHERE d.property_id IS NULL LIMIT 20",
                "property world references missing property",
            ),
        )

        errors: List[str] = []
        for sql, message in checks:
            cur = self._conn.execute(sql)
            try:
                rows = cur.fetchmany(20)
            finally:
                cur.close()
            for (missing_id,) in rows:
                errors.append(f"{message}: {missing_id}")

        if errors:
            raise ContractValidationError("; ".join(errors))

    def close(self) -> None:
        """Flush any open transaction, close SQLite connection, and remove temp storage."""
        if self._closed:
            return
        try:
            self._commit_if_needed(force=True)
        except sqlite3.Error:
            if self._in_tx:
                try:
                    self._conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                self._in_tx = False
        finally:
            self._closed = True
            self._finalizer()

    def __enter__(self) -> "StreamingRecordValidator":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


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

        return manifest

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
        validator = StreamingRecordValidator(db_path=db_path)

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

                supports_canonical_stream = (
                    type(adapter).stream_facts is not BaseSourceAdapter.stream_facts
                )
                if supports_canonical_stream:
                    for fact in adapter.stream_facts(limit=limit_per_source):
                        validator.validate_record(fact)

                        src_raw += 1
                        src_norm += 1
                        src_facts_count += 1
                        total_raw += 1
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

                    for raw in adapter.extract_raw_records(limit=limit_per_source):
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
                            validator.validate_record(fact)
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
                            validator.validate_record(fact)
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

                version = getattr(adapter, "version", "unknown")
                license_str = getattr(adapter, "license", "unknown")
                uri = getattr(adapter, "source_uri", str(resolved_file))

                last_art = getattr(adapter, "last_artifact", None)
                art_dict = (
                    last_art.to_dict()
                    if last_art is not None and hasattr(last_art, "to_dict")
                    else None
                )

                source_summaries[src_key] = {
                    "source_name": src_key,
                    "version": version,
                    "license": license_str,
                    "uri": uri,
                    "artifact": art_dict,
                    "facts_emitted": src_facts_count if src_facts_count else src_raw,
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
                )

            self._create_intra_generation_aliases(payload_dir, output_format)

            for real_path in (payload_jsonl_path, payload_casl_path, payload_pw_path):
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
        )
