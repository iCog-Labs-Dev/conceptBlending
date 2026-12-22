"""Scalable disk-backed contract validation, quality reporting, and snapshot auditing."""

from __future__ import annotations

from collections import defaultdict
from enum import Enum
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import tempfile
from typing import AbstractSet, Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
import weakref

from .sinks import fact_to_dict
from v_predicate_contract import (
    CONTRACT_VERSION,
    ContractValidationError,
    FactKind,
    FactOrigin,
    PERSPECTIVE_ROLES,
    Perspective,
)

QUALITY_REPORT_VERSION = "quality-report/1"
_SYMBOL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PROV_LINE_SOURCE_RE = re.compile(
    r"\(evidence_provenance\s+[A-Za-z_][A-Za-z0-9_]*\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
_MISSING = object()
_MAX_DIAGNOSTIC_ERRORS = 50
_MAX_REPORTED_PREDICATE_HEADS = 256
_PREDICATE_HEAD_AGGREGATION_POLICY = "top_k_by_frequency_desc_head_asc"

_VALID_ORIGINS = frozenset(origin.value for origin in FactOrigin)
_VALID_KINDS = frozenset(kind.value for kind in FactKind)
_CASL_KINDS = frozenset(
    {
        FactKind.SORT.value,
        FactKind.OPERATION.value,
        FactKind.OPERATION_SIGNATURE.value,
        FactKind.PREDICATE.value,
        FactKind.PREDICATE_SIGNATURE.value,
        FactKind.AXIOM.value,
        FactKind.PERSPECTIVE_DEFINITION.value,
        FactKind.SUBPERSPECTIVE.value,
        FactKind.PERSPECTIVE_MATCH.value,
    }
)
_PW_KINDS = frozenset(
    {
        FactKind.PROPERTY.value,
        FactKind.PROPERTY_WORLD.value,
        FactKind.PERSPECTIVE_MATCH.value,
    }
)
_PRIMARY_EDGE_KINDS = frozenset(
    {
        FactKind.SORT.value,
        FactKind.OPERATION.value,
        FactKind.PREDICATE.value,
        FactKind.AXIOM.value,
        FactKind.PROPERTY.value,
        FactKind.PROPERTY_WORLD.value,
    }
)
_EDGE_KINDS = _PRIMARY_EDGE_KINDS | frozenset(
    {
        FactKind.OPERATION_SIGNATURE.value,
        FactKind.PREDICATE_SIGNATURE.value,
    }
)


_CANONICAL_JSON = json.JSONEncoder(
    sort_keys=True,
    ensure_ascii=False,
    separators=(",", ":"),
)


def _file_sha256(path: Path) -> str:
    """Compute SHA-256 digest of a file in streaming chunks."""
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def record_content_sha256(record: Any) -> str:
    """Compute deterministic SHA-256 digest over canonical serialized record content."""
    payload = fact_to_dict(record)
    canonical = _CANONICAL_JSON.encode(payload)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def is_balanced_metta_expression(value: Any) -> bool:
    """Return True if value is a balanced parenthesized MeTTa S-expression."""
    if not isinstance(value, str) or not value.startswith("(") or not value.endswith(")"):
        return False
    depth = 0
    quoted = False
    escaped = False
    for char in value:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not quoted


def _extract_attr(obj: Any, name: str) -> Any:
    if type(obj) is dict:
        return obj.get(name, _MISSING)
    if isinstance(obj, dict):
        return obj.get(name, _MISSING)
    return getattr(obj, name, _MISSING)


def _require_symbol_value(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not _SYMBOL.fullmatch(value):
        raise ContractValidationError(
            f"{field_name} must be a canonical MeTTa symbol, received {value!r}"
        )
    return value


def _require_expression_value(value: Any, field_name: str) -> str:
    if not is_balanced_metta_expression(value):
        raise ContractValidationError(f"{field_name} is not a balanced MeTTa expression")
    return str(value)


def _require_canonical_perspective(value: Any, field_name: str = "perspective") -> str:
    if isinstance(value, Perspective):
        return value.value
    if isinstance(value, str):
        try:
            return Perspective(value).value
        except ValueError as err:
            raise ContractValidationError(
                f"{field_name} must be a canonical snake_case Perspective, received {value!r}"
            ) from err
    raise ContractValidationError(f"{field_name} must be a Perspective, received {value!r}")


def _extract_predicate_head(expr: str) -> str:
    inner = expr.strip()[1:-1].strip()
    if not inner:
        return ""
    return inner.split(None, 1)[0]


def _validate_truth(record: Any) -> Tuple[float, float]:
    truth = _extract_attr(record, "truth")
    if truth is _MISSING or truth is None:
        raise ContractValidationError("truth value is required")
    strength = _extract_attr(truth, "strength")
    confidence = _extract_attr(truth, "confidence")
    for name, val in (("strength", strength), ("confidence", confidence)):
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise ContractValidationError(f"{name} must be a finite number in [0, 1]")
        fval = float(val)
        if not math.isfinite(fval) or not 0.0 <= fval <= 1.0:
            raise ContractValidationError(f"{name} must be finite and in [0, 1]")
    return float(strength), float(confidence)


def _validate_provenance(record: Any) -> Tuple[str, str, str]:
    prov = _extract_attr(record, "provenance")
    if prov is _MISSING or prov is None:
        raise ContractValidationError("provenance is required")
    source = _require_symbol_value(_extract_attr(prov, "source"), "provenance.source")
    transformation = _require_symbol_value(
        _extract_attr(prov, "transformation"), "provenance.transformation"
    )
    for field_name in ("source_record_id", "source_uri", "source_version", "license"):
        val = _extract_attr(prov, field_name)
        if not isinstance(val, str) or not val.strip():
            raise ContractValidationError(f"provenance.{field_name} must not be empty")

    origin_raw = _extract_attr(prov, "origin")
    origin_val = origin_raw.value if isinstance(origin_raw, Enum) else origin_raw
    if not isinstance(origin_val, str) or origin_val not in _VALID_ORIGINS:
        raise ContractValidationError(f"invalid provenance.origin: {origin_raw!r}")

    return source, transformation, origin_val


def _validate_kind(record: Any) -> str:
    kind_raw = _extract_attr(record, "kind")
    kind_val = kind_raw.value if isinstance(kind_raw, Enum) else kind_raw
    if not isinstance(kind_val, str) or kind_val not in _VALID_KINDS:
        raise ContractValidationError(f"invalid or missing fact kind: {kind_raw!r}")
    return kind_val


def _validate_kind_specific_fields(
    record: Any,
    kind_val: str,
    transformation: str,
    origin_val: str,
    confidence: float,
) -> Dict[str, Optional[str]]:
    """Validate edge, symbol, expression, perspective, and origin invariants by FactKind."""
    edge_id: Optional[str] = None
    perspective: Optional[str] = None
    property_id: Optional[str] = None
    property_name: Optional[str] = None
    concept: Optional[str] = None
    predicate_head: Optional[str] = None

    evidence_id = str(_extract_attr(record, "evidence_id"))
    if kind_val in _EDGE_KINDS:
        edge_id = _require_symbol_value(_extract_attr(record, "edge_id"), "edge_id")
        if kind_val in _PRIMARY_EDGE_KINDS and evidence_id != edge_id:
            raise ContractValidationError(
                "primary facts must use the same evidence_id and edge_id"
            )

    if kind_val == FactKind.PERSPECTIVE_DEFINITION.value:
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        role = _require_symbol_value(_extract_attr(record, "role"), "role")
        if PERSPECTIVE_ROLES[Perspective(perspective)] != role:
            raise ContractValidationError(
                f"role {role!r} does not match perspective {perspective!r}"
            )
    elif kind_val == FactKind.SUBPERSPECTIVE.value:
        parent = _require_canonical_perspective(_extract_attr(record, "parent"), "parent")
        child = _require_canonical_perspective(_extract_attr(record, "child"), "child")
        if parent == child:
            raise ContractValidationError("a perspective cannot be its own subperspective")
    elif kind_val == FactKind.PERSPECTIVE_MATCH.value:
        _require_canonical_perspective(_extract_attr(record, "requested"), "requested")
        effective = _require_canonical_perspective(_extract_attr(record, "effective"), "effective")
        role = _require_symbol_value(_extract_attr(record, "role"), "role")
        if PERSPECTIVE_ROLES[Perspective(effective)] != role:
            raise ContractValidationError(
                f"role {role!r} does not match effective perspective {effective!r}"
            )
        perspective = effective
    elif kind_val == FactKind.SORT.value:
        concept = _require_symbol_value(_extract_attr(record, "concept"), "concept")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        _require_symbol_value(_extract_attr(record, "sort"), "sort")
    elif kind_val == FactKind.OPERATION.value:
        concept = _require_symbol_value(_extract_attr(record, "concept"), "concept")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        _require_symbol_value(_extract_attr(record, "operation"), "operation")
    elif kind_val == FactKind.OPERATION_SIGNATURE.value:
        _require_expression_value(_extract_attr(record, "signature"), "signature")
    elif kind_val == FactKind.PREDICATE.value:
        concept = _require_symbol_value(_extract_attr(record, "concept"), "concept")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        pred_expr = _require_expression_value(_extract_attr(record, "predicate"), "predicate")
        predicate_head = _extract_predicate_head(pred_expr)
    elif kind_val == FactKind.PREDICATE_SIGNATURE.value:
        _require_expression_value(_extract_attr(record, "signature"), "signature")
    elif kind_val == FactKind.AXIOM.value:
        concept = _require_symbol_value(_extract_attr(record, "concept"), "concept")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        _require_expression_value(_extract_attr(record, "axiom"), "axiom")
    elif kind_val == FactKind.PROPERTY.value:
        concept = _require_symbol_value(_extract_attr(record, "concept"), "concept")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        property_id = _require_symbol_value(_extract_attr(record, "property_id"), "property_id")
        property_name = _require_symbol_value(
            _extract_attr(record, "property_name"), "property_name"
        )
    elif kind_val == FactKind.PROPERTY_WORLD.value:
        property_id = _require_symbol_value(_extract_attr(record, "property_id"), "property_id")
        perspective = _require_canonical_perspective(_extract_attr(record, "perspective"))
        _require_symbol_value(_extract_attr(record, "world"), "world")
        is_heuristic = (
            transformation == "wordnet_heuristic_world_projection"
            or "heuristic" in transformation
            or "generated" in transformation
        )
        if is_heuristic and origin_val == FactOrigin.ASSERTED.value:
            raise ContractValidationError(
                "generated possible world cannot use asserted provenance origin"
            )
        if origin_val == FactOrigin.GENERATED.value and confidence > 0.85:
            raise ContractValidationError(
                "generated possible world confidence must be discounted (<= 0.85)"
            )

    return {
        "edge_id": edge_id,
        "perspective": perspective,
        "property_id": property_id,
        "property_name": property_name,
        "concept": concept,
        "predicate_head": predicate_head,
    }


def _cleanup_sqlite_resources(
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


def _open_bounded_sqlite(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), isolation_level=None)
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = FILE")
    conn.execute("PRAGMA cache_size = -4096")
    conn.execute("PRAGMA locking_mode = EXCLUSIVE")
    return conn


class StreamingQualityValidator:
    """Bounded-RAM disk-backed SQLite contract validator and quality report builder."""

    def __init__(
        self,
        db_path: Optional[Union[str, Path]] = None,
        batch_size: int = 5000,
        strict_unique: bool = True,
        raise_on_error: bool = True,
        allowed_sources: Optional[AbstractSet[str]] = None,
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
        self._strict_unique = strict_unique
        self._raise_on_error = raise_on_error
        self._allowed_sources: Optional[frozenset[str]] = (
            frozenset(allowed_sources) if allowed_sources is not None else None
        )
        self._in_tx = False
        self._pending_ops = 0
        self._closed = False
        self._finalized = False

        self._conn = _open_bounded_sqlite(self._db_path)
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS seen_evidence ("
            "evidence_id TEXT PRIMARY KEY, "
            "content_sha256 TEXT NOT NULL)"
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
            "evidence_id TEXT NOT NULL, "
            "property_id TEXT NOT NULL, "
            "eval_perspective TEXT NOT NULL)"
        )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS predicate_heads ("
            "head TEXT PRIMARY KEY, "
            "count INTEGER NOT NULL)"
        )

        self._finalizer = weakref.finalize(
            self,
            _cleanup_sqlite_resources,
            self._conn,
            self._temp_dir,
        )

        # Bounded O(1) histogram counters
        self._accepted_facts = 0
        self._rejected_facts = 0
        self._duplicates_deduplicated = 0
        self._duplicate_conflicts = 0
        self._unresolved_references = 0
        self._errors: List[str] = []
        self._total_error_count = 0

        self._provenance_by_source: Dict[str, int] = defaultdict(int)
        self._origin_counts: Dict[str, int] = defaultdict(int)
        self._perspective_counts: Dict[str, int] = defaultdict(int)
        self._kind_counts: Dict[str, int] = defaultdict(int)
        self._distinct_predicate_heads = 0
        self._bounded_predicate_heads: Dict[str, int] = {}

        self._min_strength: Optional[float] = None
        self._max_strength: Optional[float] = None
        self._sum_strength = 0.0
        self._min_confidence: Optional[float] = None
        self._max_confidence: Optional[float] = None
        self._sum_confidence = 0.0

        self._adapter_stats: Dict[str, Dict[str, Any]] = {}
        self._cross_perspective: Dict[str, Any] = {
            "equal_perspective_count": 0,
            "cross_perspective_count": 0,
            "total_property_world_mappings": 0,
            "pairs": {},
        }

    def _begin_if_needed(self) -> None:
        if not self._in_tx:
            self._conn.execute("BEGIN")
            self._in_tx = True

    def _commit_if_needed(self, force: bool = False) -> None:
        if self._in_tx and (force or self._pending_ops >= self._batch_size):
            self._conn.execute("COMMIT")
            self._in_tx = False
            self._pending_ops = 0

    def _record_error(self, message: str) -> None:
        self._total_error_count += 1
        if len(self._errors) < _MAX_DIAGNOSTIC_ERRORS:
            self._errors.append(message)

    def record_external_rejection(self, message: str) -> None:
        """Record a malformed-record rejection discovered outside validate_record()."""
        self._rejected_facts += 1
        self._record_error(message)

    def _handle_validation_failure(self, message: str) -> bool:
        self._rejected_facts += 1
        self._record_error(message)
        if self._raise_on_error:
            raise ContractValidationError(message)
        return False

    def _ensure_adapter_bucket(self, source: str) -> Dict[str, Any]:
        bucket = self._adapter_stats.get(source)
        if bucket is None:
            bucket = {
                "accepted_facts": 0,
                "casl_facts": 0,
                "property_world_facts": 0,
                "origins": defaultdict(int),
                "perspectives": defaultdict(int),
                "kinds": defaultdict(int),
            }
            self._adapter_stats[source] = bucket
        return bucket

    def _update_histograms(
        self,
        *,
        source: str,
        origin_val: str,
        kind_val: str,
        perspective: Optional[str],
        strength: float,
        confidence: float,
    ) -> None:
        self._accepted_facts += 1
        self._provenance_by_source[source] += 1
        self._origin_counts[origin_val] += 1
        self._kind_counts[kind_val] += 1
        if perspective is not None:
            self._perspective_counts[perspective] += 1

        self._min_strength = strength if self._min_strength is None else min(self._min_strength, strength)
        self._max_strength = strength if self._max_strength is None else max(self._max_strength, strength)
        self._sum_strength += strength
        self._min_confidence = (
            confidence if self._min_confidence is None else min(self._min_confidence, confidence)
        )
        self._max_confidence = (
            confidence if self._max_confidence is None else max(self._max_confidence, confidence)
        )
        self._sum_confidence += confidence

        bucket = self._ensure_adapter_bucket(source)
        bucket["accepted_facts"] += 1
        if kind_val in _CASL_KINDS:
            bucket["casl_facts"] += 1
        if kind_val in _PW_KINDS:
            bucket["property_world_facts"] += 1
        bucket["origins"][origin_val] += 1
        bucket["kinds"][kind_val] += 1
        if perspective is not None:
            bucket["perspectives"][perspective] += 1

    def validate_record(
        self,
        record: Any,
        *,
        expected_source: Optional[str] = None,
    ) -> bool:
        """Validate a single record against v-predicate/1 and register identifiers in SQLite.

        Returns True when accepted as a new record, or False when deduplicated (or rejected in
        non-raising diagnostic mode).
        """
        if self._closed:
            raise RuntimeError("StreamingQualityValidator is closed")
        self._begin_if_needed()

        try:
            ev_id = _require_symbol_value(_extract_attr(record, "evidence_id"), "evidence_id")
            kind_val = _validate_kind(record)
            strength, confidence = _validate_truth(record)
            source, transformation, origin_val = _validate_provenance(record)
            if expected_source is not None and source != expected_source:
                raise ContractValidationError(
                    f"provenance.source {source!r} does not match active ingestion source "
                    f"{expected_source!r}"
                )
            if self._allowed_sources is not None and source not in self._allowed_sources:
                raise ContractValidationError(
                    f"provenance.source {source!r} is absent from declared source lineage "
                    f"{sorted(self._allowed_sources)}"
                )
            details = _validate_kind_specific_fields(
                record, kind_val, transformation, origin_val, confidence
            )
        except ContractValidationError as err:
            return self._handle_validation_failure(str(err))

        content_sha = record_content_sha256(record)

        cur = self._conn.execute(
            "INSERT OR IGNORE INTO seen_evidence(evidence_id, content_sha256) VALUES (?, ?)",
            (ev_id, content_sha),
        )
        inserted = cur.rowcount == 1
        cur.close()

        if not inserted:
            if self._strict_unique:
                return self._handle_validation_failure(f"duplicate evidence_id: {ev_id}")
            sel = self._conn.execute(
                "SELECT content_sha256 FROM seen_evidence WHERE evidence_id = ?",
                (ev_id,),
            )
            existing = sel.fetchone()
            sel.close()
            stored_sha = str(existing[0]) if existing is not None else ""
            if stored_sha == content_sha:
                self._duplicates_deduplicated += 1
                return False
            self._duplicate_conflicts += 1
            return self._handle_validation_failure(f"conflicting duplicate evidence_id: {ev_id}")

        edge_id = details["edge_id"]
        perspective = details["perspective"]
        property_id = details["property_id"]
        property_name = details["property_name"]
        concept = details["concept"]

        if kind_val == FactKind.PROPERTY.value and property_id is not None:
            pcur = self._conn.execute(
                "INSERT OR IGNORE INTO prop_decls("
                "property_id, concept, perspective, property_name) "
                "VALUES (?, ?, ?, ?)",
                (property_id, concept or "", perspective or "", property_name or ""),
            )
            inserted_prop = pcur.rowcount == 1
            pcur.close()
            if not inserted_prop:
                p_sel = self._conn.execute(
                    "SELECT concept, perspective, property_name "
                    "FROM prop_decls WHERE property_id = ?",
                    (property_id,),
                )
                prev = p_sel.fetchone()
                p_sel.close()
                if prev is not None and prev != (concept or "", perspective or "", property_name or ""):
                    return self._handle_validation_failure(
                        f"conflicting property declaration: {property_id}"
                    )

        if kind_val == FactKind.OPERATION.value and edge_id is not None:
            self._conn.execute(
                "INSERT OR IGNORE INTO op_edges(edge_id) VALUES (?)",
                (edge_id,),
            )
        elif kind_val == FactKind.OPERATION_SIGNATURE.value and edge_id is not None:
            self._conn.execute(
                "INSERT INTO pending_op_sigs(evidence_id, edge_id) VALUES (?, ?)",
                (ev_id, edge_id),
            )
        elif kind_val == FactKind.PREDICATE.value and edge_id is not None:
            self._conn.execute(
                "INSERT OR IGNORE INTO pred_edges(edge_id) VALUES (?)",
                (edge_id,),
            )
        elif kind_val == FactKind.PREDICATE_SIGNATURE.value and edge_id is not None:
            self._conn.execute(
                "INSERT INTO pending_pred_sigs(evidence_id, edge_id) VALUES (?, ?)",
                (ev_id, edge_id),
            )
        elif kind_val == FactKind.PROPERTY_WORLD.value and property_id is not None:
            self._conn.execute(
                "INSERT INTO pending_pw_refs(evidence_id, property_id, eval_perspective) "
                "VALUES (?, ?, ?)",
                (ev_id, property_id, perspective or ""),
            )

        predicate_head = details["predicate_head"]
        if predicate_head:
            self._conn.execute(
                "INSERT INTO predicate_heads(head, count) VALUES (?, 1) "
                "ON CONFLICT(head) DO UPDATE SET count = count + 1",
                (predicate_head,),
            )

        self._update_histograms(
            source=source,
            origin_val=origin_val,
            kind_val=kind_val,
            perspective=perspective,
            strength=strength,
            confidence=confidence,
        )

        self._pending_ops += 1
        self._commit_if_needed()
        return True

    def finalize_validation(self) -> None:
        """Execute bounded SQL LEFT JOIN reference checks and cross-perspective aggregation."""
        if self._closed:
            raise RuntimeError("StreamingQualityValidator is closed")
        self._commit_if_needed(force=True)

        checks: Tuple[Tuple[str, str, str], ...] = (
            (
                "SELECT COUNT(*) FROM pending_op_sigs p "
                "LEFT JOIN op_edges e ON p.edge_id = e.edge_id WHERE e.edge_id IS NULL",
                "SELECT p.edge_id FROM pending_op_sigs p "
                "LEFT JOIN op_edges e ON p.edge_id = e.edge_id "
                "WHERE e.edge_id IS NULL LIMIT 20",
                "operation signature references missing edge",
            ),
            (
                "SELECT COUNT(*) FROM pending_pred_sigs p "
                "LEFT JOIN pred_edges e ON p.edge_id = e.edge_id WHERE e.edge_id IS NULL",
                "SELECT p.edge_id FROM pending_pred_sigs p "
                "LEFT JOIN pred_edges e ON p.edge_id = e.edge_id "
                "WHERE e.edge_id IS NULL LIMIT 20",
                "predicate signature references missing edge",
            ),
            (
                "SELECT COUNT(*) FROM pending_pw_refs p "
                "LEFT JOIN prop_decls d ON p.property_id = d.property_id WHERE d.property_id IS NULL",
                "SELECT p.property_id FROM pending_pw_refs p "
                "LEFT JOIN prop_decls d ON p.property_id = d.property_id "
                "WHERE d.property_id IS NULL LIMIT 20",
                "property world references missing property",
            ),
        )

        ref_errors: List[str] = []
        unresolved_total = 0
        for count_sql, sample_sql, message in checks:
            cnt_cur = self._conn.execute(count_sql)
            try:
                cnt_row = cnt_cur.fetchone()
                unresolved_total += int(cnt_row[0]) if cnt_row else 0
            finally:
                cnt_cur.close()

            cur = self._conn.execute(sample_sql)
            try:
                rows = cur.fetchmany(20)
            finally:
                cur.close()
            for (missing_id,) in rows:
                err_msg = f"{message}: {missing_id}"
                ref_errors.append(err_msg)
                self._record_error(err_msg)

        self._unresolved_references = unresolved_total

        # Bounded SQL aggregation for cross-perspective mappings
        cp_cur = self._conn.execute(
            "SELECT d.perspective, p.eval_perspective, COUNT(*) "
            "FROM pending_pw_refs p "
            "JOIN prop_decls d ON p.property_id = d.property_id "
            "GROUP BY d.perspective, p.eval_perspective "
            "ORDER BY d.perspective, p.eval_perspective"
        )
        equal_cnt = 0
        cross_cnt = 0
        pairs: Dict[str, int] = {}
        try:
            for decl_p, eval_p, cnt in cp_cur:
                count_val = int(cnt)
                if decl_p == eval_p:
                    equal_cnt += count_val
                else:
                    cross_cnt += count_val
                pairs[f"{decl_p}->{eval_p}"] = count_val
        finally:
            cp_cur.close()

        self._cross_perspective = {
            "equal_perspective_count": equal_cnt,
            "cross_perspective_count": cross_cnt,
            "total_property_world_mappings": equal_cnt + cross_cnt,
            "pairs": dict(sorted(pairs.items())),
        }

        cnt_heads_cur = self._conn.execute("SELECT COUNT(*) FROM predicate_heads")
        try:
            row = cnt_heads_cur.fetchone()
            self._distinct_predicate_heads = int(row[0]) if row else 0
        finally:
            cnt_heads_cur.close()

        top_heads_cur = self._conn.execute(
            "SELECT head, count FROM predicate_heads "
            "ORDER BY count DESC, head ASC LIMIT ?",
            (_MAX_REPORTED_PREDICATE_HEADS,),
        )
        try:
            self._bounded_predicate_heads = {
                str(head): int(cnt) for head, cnt in top_heads_cur
            }
        finally:
            top_heads_cur.close()

        self._finalized = True

        if ref_errors and self._raise_on_error:
            raise ContractValidationError("; ".join(ref_errors))

    def build_quality_report(
        self,
        *,
        source_lineage: Optional[Dict[str, Dict[str, Any]]] = None,
        stale_checks: Optional[Dict[str, Any]] = None,
        parity_checks: Optional[Dict[str, Any]] = None,
        extra_errors: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        """Build a strictly deterministic quality_report.json payload (no timestamps or nonces)."""
        if not self._finalized and not self._closed:
            self.finalize_validation()

        all_errors = list(self._errors)
        total_errors = self._total_error_count
        if extra_errors:
            for err in extra_errors:
                total_errors += 1
                if len(all_errors) < _MAX_DIAGNOSTIC_ERRORS:
                    all_errors.append(err)

        stale_payload = dict(stale_checks) if stale_checks is not None else {
            "checked_sources": len(source_lineage) if source_lineage else 0,
            "stale_snapshot_detected": False,
            "stale_sources": [],
        }
        stale_count = len(stale_payload.get("stale_sources", []))

        parity_payload = dict(parity_checks) if parity_checks is not None else {
            "checked": False,
            "jsonl_only_count": 0,
            "metta_only_count": 0,
            "malformed_jsonl_lines": 0,
            "malformed_metta_lines": 0,
            "manifest_errors": [],
        }

        has_failures = (
            total_errors > 0
            or self._rejected_facts > 0
            or self._duplicate_conflicts > 0
            or self._unresolved_references > 0
            or stale_count > 0
            or bool(stale_payload.get("stale_snapshot_detected"))
            or parity_payload.get("jsonl_only_count", 0) > 0
            or parity_payload.get("metta_only_count", 0) > 0
            or parity_payload.get("malformed_jsonl_lines", 0) > 0
            or parity_payload.get("malformed_metta_lines", 0) > 0
            or len(parity_payload.get("manifest_errors", [])) > 0
        )

        count = self._accepted_facts
        truth_audit = {
            "count": count,
            "min_strength": round(self._min_strength, 6) if self._min_strength is not None else None,
            "max_strength": round(self._max_strength, 6) if self._max_strength is not None else None,
            "mean_strength": round(self._sum_strength / count, 6) if count > 0 else None,
            "min_confidence": round(self._min_confidence, 6) if self._min_confidence is not None else None,
            "max_confidence": round(self._max_confidence, 6) if self._max_confidence is not None else None,
            "mean_confidence": round(self._sum_confidence / count, 6) if count > 0 else None,
        }

        adapters_out: Dict[str, Dict[str, Any]] = {}
        for src_name in sorted(self._adapter_stats):
            raw_b = self._adapter_stats[src_name]
            adapters_out[src_name] = {
                "accepted_facts": raw_b["accepted_facts"],
                "casl_facts": raw_b["casl_facts"],
                "property_world_facts": raw_b["property_world_facts"],
                "origins": dict(sorted(raw_b["origins"].items())),
                "perspectives": dict(sorted(raw_b["perspectives"].items())),
                "kinds": dict(sorted(raw_b["kinds"].items())),
            }

        sanitized_lineage: Dict[str, Dict[str, Any]] = {}
        if source_lineage:
            for src_key in sorted(source_lineage):
                info = source_lineage[src_key]
                sanitized_lineage[src_key] = {
                    "source_name": str(info.get("source_name", src_key)),
                    "version": str(info.get("version", "unknown")),
                    "license": str(info.get("license", "unknown")),
                    "uri": str(info.get("uri", "")),
                    "provenance_type": str(info.get("provenance_type", "unknown")),
                    "sha256_checksum": str(info.get("sha256_checksum", "")),
                    "byte_size": int(info.get("byte_size", 0)),
                }

        casl_elements = {
            "has_sort": self._kind_counts.get(FactKind.SORT.value, 0),
            "has_operation": self._kind_counts.get(FactKind.OPERATION.value, 0),
            "operation_signature": self._kind_counts.get(FactKind.OPERATION_SIGNATURE.value, 0),
            "has_predicate": self._kind_counts.get(FactKind.PREDICATE.value, 0),
            "predicate_signature": self._kind_counts.get(FactKind.PREDICATE_SIGNATURE.value, 0),
            "has_axiom": self._kind_counts.get(FactKind.AXIOM.value, 0),
            "classified_perspective": self._kind_counts.get(FactKind.PERSPECTIVE_DEFINITION.value, 0),
            "subperspective": self._kind_counts.get(FactKind.SUBPERSPECTIVE.value, 0),
            "perspective_match": self._kind_counts.get(FactKind.PERSPECTIVE_MATCH.value, 0),
        }
        casl_elements["total"] = sum(
            self._kind_counts.get(k, 0) for k in _CASL_KINDS
        )

        pw_mappings = {
            "has_scoped_property": self._kind_counts.get(FactKind.PROPERTY.value, 0),
            "scoped_property_holds_in": self._kind_counts.get(FactKind.PROPERTY_WORLD.value, 0),
            "perspective_match": self._kind_counts.get(FactKind.PERSPECTIVE_MATCH.value, 0),
        }
        pw_mappings["total"] = sum(self._kind_counts.get(k, 0) for k in _PW_KINDS)

        return {
            "report_version": QUALITY_REPORT_VERSION,
            "contract_version": CONTRACT_VERSION,
            "validation": {
                "status": "FAILED" if has_failures else "PASSED",
                "error_count": total_errors,
                "errors": all_errors,
            },
            "summary": {
                "accepted_facts": self._accepted_facts,
                "rejected_facts": self._rejected_facts,
                "duplicates_deduplicated": self._duplicates_deduplicated,
                "duplicate_conflicts": self._duplicate_conflicts,
                "unresolved_references": self._unresolved_references,
                "stale_sources_count": stale_count,
            },
            "provenance_coverage": {
                "complete_records": self._accepted_facts,
                "missing_or_invalid_records": self._rejected_facts,
                "by_source": dict(sorted(self._provenance_by_source.items())),
            },
            "origin_coverage": dict(sorted(self._origin_counts.items())),
            "perspective_distribution": dict(sorted(self._perspective_counts.items())),
            "cross_perspective_mappings": self._cross_perspective,
            "relation_coverage": {
                "by_kind": dict(sorted(self._kind_counts.items())),
                "distinct_predicate_heads": self._distinct_predicate_heads,
                "predicate_head_limit": _MAX_REPORTED_PREDICATE_HEADS,
                "predicate_heads_truncated": (
                    self._distinct_predicate_heads > _MAX_REPORTED_PREDICATE_HEADS
                ),
                "predicate_head_policy": _PREDICATE_HEAD_AGGREGATION_POLICY,
                "predicate_heads": dict(sorted(self._bounded_predicate_heads.items())),
            },
            "casl_elements": casl_elements,
            "property_world_mappings": pw_mappings,
            "truth_value_audit": truth_audit,
            "adapters": adapters_out,
            "source_lineage": sanitized_lineage,
            "stale_snapshot_checks": stale_payload,
            "parity_checks": parity_payload,
        }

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

    def __enter__(self) -> "StreamingQualityValidator":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def _resolve_snapshot_dir(snapshot_dir: Union[str, Path]) -> Path:
    root = Path(snapshot_dir).resolve()
    current_link = root / "current"
    if current_link.exists() and not (root / "run_manifest.json").exists():
        return current_link.resolve()
    return root


def _verify_manifest(
    target_dir: Path,
) -> Tuple[Optional[Dict[str, Any]], List[str], Dict[str, Dict[str, Any]]]:
    manifest_path = target_dir / "run_manifest.json"
    errors: List[str] = []
    lineage: Dict[str, Dict[str, Any]] = {}

    if not manifest_path.is_file():
        return None, [f"Missing run_manifest.json in {target_dir}"], lineage

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        return None, [f"Corrupt run_manifest.json: {err}"], lineage

    if not isinstance(manifest, dict):
        return None, ["Invalid run_manifest.json payload (expected JSON object)"], lineage

    if manifest.get("contract_version") != CONTRACT_VERSION:
        errors.append(
            f"Incompatible contract_version: {manifest.get('contract_version')!r}"
        )

    validation = manifest.get("validation")
    if not isinstance(validation, dict) or validation.get("status") != "PASSED":
        errors.append("Manifest validation status is not PASSED")

    output_files = manifest.get("output_files")
    if not isinstance(output_files, list) or not output_files:
        errors.append("Manifest declares no output_files")
    else:
        for entry in output_files:
            if not isinstance(entry, dict):
                errors.append("Malformed output_files entry in manifest")
                continue
            filename = entry.get("filename")
            expected_size = entry.get("size_bytes")
            expected_sha = entry.get("sha256")
            if not isinstance(filename, str) or not filename or Path(filename).name != filename:
                errors.append(f"Invalid output filename in manifest: {filename!r}")
                continue
            if not isinstance(expected_size, int) or expected_size < 0:
                errors.append(f"Invalid size_bytes for {filename}")
                continue
            if not isinstance(expected_sha, str) or len(expected_sha) != 64:
                errors.append(f"Invalid sha256 digest for {filename}")
                continue

            file_path = target_dir / filename
            if file_path.is_symlink() and file_path.resolve().parent != target_dir:
                errors.append(f"Symlink {filename} escapes snapshot directory")
                continue
            if not file_path.is_file():
                errors.append(f"Missing published file {filename}")
                continue
            actual_size = file_path.stat().st_size
            if actual_size != expected_size:
                errors.append(
                    f"Size mismatch for {filename}: expected {expected_size}, got {actual_size}"
                )
            actual_sha = _file_sha256(file_path)
            if actual_sha != expected_sha:
                errors.append(f"SHA-256 mismatch for {filename}")

    raw_sources = manifest.get("sources")
    if not isinstance(raw_sources, dict):
        errors.append("Manifest declares invalid or missing sources lineage")
    else:
        for src_key in sorted(raw_sources):
            src_info = raw_sources[src_key]
            if not isinstance(src_info, dict):
                continue
            art = src_info.get("artifact")
            art_dict = art if isinstance(art, dict) else {}
            lineage[src_key] = {
                "source_name": str(src_info.get("source_name", src_key)),
                "version": str(src_info.get("version", "unknown")),
                "license": str(src_info.get("license", "unknown")),
                "uri": str(src_info.get("uri", "")),
                "provenance_type": str(art_dict.get("provenance_type", "unknown")),
                "sha256_checksum": str(art_dict.get("sha256_checksum", "")),
                "byte_size": int(art_dict.get("byte_size", 0)),
            }

    return manifest, errors, lineage


def _check_stale_sources(
    manifest: Optional[Dict[str, Any]],
    expected_artifacts: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    if not expected_artifacts or not isinstance(manifest, dict):
        return {
            "checked_sources": 0,
            "stale_snapshot_detected": False,
            "stale_sources": [],
        }

    manifest_sources = manifest.get("sources")
    if not isinstance(manifest_sources, dict):
        return {
            "checked_sources": 0,
            "stale_snapshot_detected": False,
            "stale_sources": [],
        }

    stale_sources: List[Dict[str, Any]] = []
    checked = 0

    for src_key in sorted(manifest_sources):
        if src_key not in expected_artifacts:
            continue
        checked += 1
        src_info = manifest_sources[src_key]
        exp_art = expected_artifacts[src_key]
        exp_sha = (
            str(exp_art.get("sha256_checksum", ""))
            if isinstance(exp_art, Mapping)
            else str(getattr(exp_art, "sha256_checksum", ""))
        )
        exp_ver = (
            str(exp_art.get("source_version") or exp_art.get("version") or "")
            if isinstance(exp_art, Mapping)
            else str(getattr(exp_art, "source_version", ""))
        )

        act_art = src_info.get("artifact") if isinstance(src_info, dict) else None
        act_sha = str(act_art.get("sha256_checksum", "")) if isinstance(act_art, dict) else ""
        act_ver = (
            str(act_art.get("source_version") or src_info.get("version") or "")
            if isinstance(act_art, dict) and isinstance(src_info, dict)
            else str(src_info.get("version", "")) if isinstance(src_info, dict) else ""
        )

        sha_mismatch = bool(exp_sha and act_sha != exp_sha)
        ver_mismatch = bool(exp_ver and act_ver != exp_ver)
        if sha_mismatch or ver_mismatch:
            stale_sources.append(
                {
                    "source": src_key,
                    "expected_sha256": exp_sha,
                    "actual_sha256": act_sha,
                    "expected_version": exp_ver,
                    "actual_version": act_ver,
                }
            )

    return {
        "checked_sources": checked,
        "stale_snapshot_detected": len(stale_sources) > 0,
        "stale_sources": stale_sources,
    }


def _is_safe_snapshot_file(file_path: Path, target_dir: Path) -> bool:
    """Return True if file_path is a regular file contained within target_dir."""
    if file_path.is_symlink() and file_path.resolve().parent != target_dir:
        return False
    return file_path.is_file()


def _stream_audit_files(
    target_dir: Path,
    validator: StreamingQualityValidator,
    parity_conn: sqlite3.Connection,
    *,
    allowed_sources: Optional[AbstractSet[str]] = None,
) -> Tuple[Dict[str, Any], List[str]]:
    jsonl_path = target_dir / "canonical_records.jsonl"
    casl_path = target_dir / "V_CASL_Facts.metta"
    pw_path = target_dir / "V_PropertyWorldKB.metta"

    malformed_jsonl = 0
    malformed_metta = 0
    extra_errors: List[str] = []

    for candidate in (jsonl_path, casl_path, pw_path):
        if candidate.is_symlink() and candidate.resolve().parent != target_dir:
            if len(extra_errors) < _MAX_DIAGNOSTIC_ERRORS:
                extra_errors.append(
                    f"Symlink {candidate.name} escapes snapshot directory"
                )

    has_jsonl = _is_safe_snapshot_file(jsonl_path, target_dir)
    has_metta = _is_safe_snapshot_file(casl_path, target_dir) or _is_safe_snapshot_file(
        pw_path, target_dir
    )

    if has_jsonl:
        parity_conn.execute("BEGIN")
        ops = 0
        with jsonl_path.open("r", encoding="utf-8", errors="replace") as jf:
            for line_no, raw_line in enumerate(jf, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as err:
                    malformed_jsonl += 1
                    msg = f"canonical_records.jsonl line {line_no}: malformed JSON ({err})"
                    validator.record_external_rejection(msg)
                    continue
                if not isinstance(rec, dict):
                    malformed_jsonl += 1
                    msg = f"canonical_records.jsonl line {line_no}: expected JSON object"
                    validator.record_external_rejection(msg)
                    continue

                validator.validate_record(rec)
                ev_id = rec.get("evidence_id")
                if isinstance(ev_id, str) and ev_id:
                    parity_conn.execute(
                        "INSERT INTO parity(evidence_id, in_jsonl, in_metta) VALUES (?, 1, 0) "
                        "ON CONFLICT(evidence_id) DO UPDATE SET in_jsonl = 1",
                        (ev_id,),
                    )
                    ops += 1
                    if ops >= 5000:
                        parity_conn.execute("COMMIT")
                        parity_conn.execute("BEGIN")
                        ops = 0
        parity_conn.execute("COMMIT")

    for metta_path in (casl_path, pw_path):
        if not _is_safe_snapshot_file(metta_path, target_dir):
            continue
        parity_conn.execute("BEGIN")
        ops = 0
        with metta_path.open("r", encoding="utf-8", errors="replace") as mf:
            for line_no, raw_line in enumerate(mf, start=1):
                line = raw_line.strip()
                if not line or line.startswith(";"):
                    continue
                if not line.startswith("(: ") or not is_balanced_metta_expression(line):
                    malformed_metta += 1
                    msg = f"{metta_path.name} line {line_no}: malformed or unbalanced MeTTa expression"
                    if len(extra_errors) < _MAX_DIAGNOSTIC_ERRORS:
                        extra_errors.append(msg)
                    continue
                if "(≞ (evidence_provenance " in line:
                    m = _PROV_LINE_SOURCE_RE.search(line)
                    if m is not None:
                        prov_source = m.group(1)
                        if allowed_sources is not None and prov_source not in allowed_sources:
                            validator.record_external_rejection(
                                f"{metta_path.name} line {line_no}: provenance source "
                                f"{prov_source!r} is absent from declared source lineage "
                                f"{sorted(allowed_sources)}"
                            )
                    continue
                parts = line.split(None, 2)
                if len(parts) >= 2:
                    ev_id = parts[1]
                    parity_conn.execute(
                        "INSERT INTO parity(evidence_id, in_jsonl, in_metta) VALUES (?, 0, 1) "
                        "ON CONFLICT(evidence_id) DO UPDATE SET in_metta = 1",
                        (ev_id,),
                    )
                    ops += 1
                    if ops >= 5000:
                        parity_conn.execute("COMMIT")
                        parity_conn.execute("BEGIN")
                        ops = 0
        parity_conn.execute("COMMIT")

    jsonl_only = 0
    metta_only = 0
    if has_jsonl and has_metta:
        cur = parity_conn.execute(
            "SELECT COUNT(*) FROM parity WHERE in_jsonl = 1 AND in_metta = 0"
        )
        jsonl_only = int((cur.fetchone() or (0,))[0])
        cur.close()

        cur = parity_conn.execute(
            "SELECT COUNT(*) FROM parity WHERE in_jsonl = 0 AND in_metta = 1"
        )
        metta_only = int((cur.fetchone() or (0,))[0])
        cur.close()

        if jsonl_only > 0 or metta_only > 0:
            sample_cur = parity_conn.execute(
                "SELECT evidence_id, in_jsonl, in_metta FROM parity "
                "WHERE in_jsonl != in_metta ORDER BY evidence_id LIMIT 20"
            )
            try:
                for ev_id, in_j, in_m in sample_cur.fetchmany(20):
                    side = "missing from MeTTa" if in_j and not in_m else "missing from JSONL"
                    if len(extra_errors) < _MAX_DIAGNOSTIC_ERRORS:
                        extra_errors.append(f"JSONL/MeTTa parity mismatch ({side}): {ev_id}")
            finally:
                sample_cur.close()

    return (
        {
            "checked": has_jsonl and has_metta,
            "jsonl_only_count": jsonl_only,
            "metta_only_count": metta_only,
            "malformed_jsonl_lines": malformed_jsonl,
            "malformed_metta_lines": malformed_metta,
            "manifest_errors": [],
        },
        extra_errors,
    )


def audit_snapshot(
    snapshot_dir: Union[str, Path],
    *,
    expected_artifacts: Optional[Mapping[str, Any]] = None,
    strict: bool = True,
) -> Dict[str, Any]:
    """Audit a published snapshot directory in bounded O(1) RAM via temporary SQLite indexes."""
    target_dir = _resolve_snapshot_dir(snapshot_dir)
    if not target_dir.is_dir():
        raise FileNotFoundError(f"Snapshot directory not found: {target_dir}")

    manifest, manifest_errors, lineage = _verify_manifest(target_dir)
    stale_checks = _check_stale_sources(manifest, expected_artifacts)
    declared_sources: Optional[frozenset[str]] = (
        frozenset(lineage.keys())
        if isinstance(manifest, dict) and isinstance(manifest.get("sources"), dict)
        else None
    )

    for stale in stale_checks.get("stale_sources", []):
        manifest_errors.append(
            f"Stale source artifact for {stale['source']}: "
            f"snapshot={stale['actual_version']}/{stale['actual_sha256'][:12]} vs "
            f"expected={stale['expected_version']}/{stale['expected_sha256'][:12]}"
        )

    with tempfile.TemporaryDirectory(prefix=".audit-") as tmp_dir:
        tmp_path = Path(tmp_dir)
        val_db = tmp_path / "validator.sqlite"
        parity_db = tmp_path / "parity.sqlite"

        parity_conn = _open_bounded_sqlite(parity_db)
        try:
            parity_conn.execute(
                "CREATE TABLE IF NOT EXISTS parity ("
                "evidence_id TEXT PRIMARY KEY, "
                "in_jsonl INTEGER NOT NULL DEFAULT 0, "
                "in_metta INTEGER NOT NULL DEFAULT 0)"
            )
            with StreamingQualityValidator(
                db_path=val_db,
                strict_unique=True,
                raise_on_error=False,
                allowed_sources=declared_sources,
            ) as validator:
                parity_checks, stream_errors = _stream_audit_files(
                    target_dir,
                    validator,
                    parity_conn,
                    allowed_sources=declared_sources,
                )
                validator.finalize_validation()
                parity_checks["manifest_errors"] = list(manifest_errors)
                all_extra_errors = list(manifest_errors) + stream_errors
                report = validator.build_quality_report(
                    source_lineage=lineage,
                    stale_checks=stale_checks,
                    parity_checks=parity_checks,
                    extra_errors=all_extra_errors,
                )
        finally:
            parity_conn.close()

    if strict and report["validation"]["status"] != "PASSED":
        err_preview = "; ".join(report["validation"]["errors"][:20]) or "snapshot audit failed"
        raise ContractValidationError(err_preview)

    return report
