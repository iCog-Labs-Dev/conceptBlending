"""Canonical JSONL, typed MeTTa, and PathMap evidence providers."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
import json
from pathlib import Path
import subprocess
from typing import Any

from .atomspace import _atom, _expressions, _parse
from .contracts import EvidenceOrigin
from .evidence import (
    EvidenceProvider,
    EvidenceTruth,
    PropertyEvidence,
    RelationEvidence,
    WorldSupportEvidence,
    canonical_identifier,
)


_CONTRACT_VERSION = "v-predicate/1"


def _origin(value: Any) -> EvidenceOrigin:
    raw = str(value or "asserted").strip().lower()
    try:
        return EvidenceOrigin(raw)
    except ValueError as error:
        raise ValueError(f"unsupported evidence origin: {value!r}") from error


def _truth(value: Any) -> EvidenceTruth:
    if not isinstance(value, Mapping):
        raise ValueError("canonical evidence requires a truth object")
    return EvidenceTruth(float(value["strength"]), float(value["confidence"]))


def _provenance(value: Any, *, fallback: str) -> tuple[str, ...]:
    if isinstance(value, Mapping):
        return (json.dumps(dict(value), sort_keys=True, separators=(",", ":")),)
    if isinstance(value, str) and value.strip() and value != "-":
        return (value.strip(),)
    return (fallback,)


def _relation_parts(value: Any) -> tuple[str, str, str] | None:
    tree = _parse(value) if isinstance(value, str) else value
    if not isinstance(tree, list) or len(tree) != 3:
        return None
    return _atom(tree[0]), _atom(tree[1]), _atom(tree[2])


def _resolve_jsonl(path: str | Path) -> Path:
    resolved = Path(path).resolve()
    if resolved.is_dir():
        if (resolved / "current").exists():
            resolved = (resolved / "current").resolve()
        for name in ("canonical_records.jsonl", "canonical_facts.jsonl"):
            candidate = resolved / name
            if candidate.is_file():
                return candidate
        raise FileNotFoundError(f"no canonical JSONL publication under {resolved}")
    if not resolved.is_file():
        raise FileNotFoundError(resolved)
    return resolved


class CanonicalJsonlEvidenceProvider(EvidenceProvider):
    """Bounded-memory adapter over Objective One's canonical publication."""

    def __init__(self, path: str | Path):
        self.path = _resolve_jsonl(path)
        self._diagnostics: set[str] = set()

    def _records(self) -> Iterator[dict[str, Any]]:
        with self.path.open(encoding="utf-8") as source:
            for line_number, raw_line in enumerate(source, start=1):
                if not raw_line.strip():
                    continue
                try:
                    record = json.loads(raw_line)
                except json.JSONDecodeError as error:
                    raise ValueError(
                        f"{self.path}:{line_number}: malformed canonical JSON"
                    ) from error
                if not isinstance(record, dict):
                    raise ValueError(f"{self.path}:{line_number}: expected JSON object")
                version = record.get("contract_version", _CONTRACT_VERSION)
                if version != _CONTRACT_VERSION:
                    raise ValueError(
                        f"{self.path}:{line_number}: unsupported contract {version!r}"
                    )
                yield record

    @staticmethod
    def _common(record: Mapping[str, Any]) -> tuple[str, EvidenceTruth, tuple[str, ...], EvidenceOrigin]:
        evidence_id = str(record["evidence_id"])
        provenance = record.get("provenance")
        origin_value = provenance.get("origin") if isinstance(provenance, Mapping) else None
        return (
            evidence_id,
            _truth(record.get("truth")),
            _provenance(provenance, fallback=f"jsonl:{evidence_id}"),
            _origin(origin_value),
        )

    def properties(self, concept: str, perspective: str) -> Iterable[PropertyEvidence]:
        concept_key = canonical_identifier(concept)
        perspective_key = canonical_identifier(perspective)
        for record in self._records():
            if record.get("kind") != "has_scoped_property":
                continue
            if canonical_identifier(str(record.get("concept", ""))) != concept_key:
                continue
            if canonical_identifier(str(record.get("perspective", ""))) != perspective_key:
                continue
            evidence_id, truth, provenance, origin = self._common(record)
            yield PropertyEvidence(
                evidence_id,
                str(record["property_id"]),
                str(record["concept"]),
                str(record["property_name"]),
                str(record["perspective"]),
                truth,
                provenance,
                origin,
            )

    def worlds(
        self,
        concept: str,
        perspective: str,
        property_ids: frozenset[str],
    ) -> Iterable[WorldSupportEvidence]:
        del concept, perspective
        selected = frozenset(canonical_identifier(item) for item in property_ids)
        for record in self._records():
            if record.get("kind") != "scoped_property_holds_in":
                continue
            property_id = str(record.get("property_id", ""))
            if canonical_identifier(property_id) not in selected:
                continue
            evidence_id, truth, provenance, origin = self._common(record)
            yield WorldSupportEvidence(
                evidence_id,
                property_id,
                str(record["world"]),
                str(record["perspective"]),
                truth,
                provenance,
                origin,
            )

    def relations(self, concept: str, perspective: str) -> Iterable[RelationEvidence]:
        concept_key = canonical_identifier(concept)
        perspective_key = canonical_identifier(perspective)
        for record in self._records():
            if record.get("kind") != "has_predicate":
                continue
            if canonical_identifier(str(record.get("concept", ""))) != concept_key:
                continue
            if canonical_identifier(str(record.get("perspective", ""))) != perspective_key:
                continue
            parts = _relation_parts(record.get("predicate"))
            if parts is None:
                self._diagnostics.add(
                    f"unsupported non-binary predicate {record.get('evidence_id', '<unknown>')}"
                )
                continue
            evidence_id, truth, provenance, origin = self._common(record)
            yield RelationEvidence(
                evidence_id,
                parts[0],
                parts[1],
                parts[2],
                str(record["perspective"]),
                truth,
                provenance,
                origin,
                str(record["evaluation_perspective"])
                if record.get("evaluation_perspective")
                else None,
            )

    def diagnostics(self) -> tuple[str, ...]:
        return tuple(sorted(self._diagnostics))


def _metta_records(paths: Sequence[Path]) -> Iterator[dict[str, Any]]:
    """Pair each canonical typed MeTTa fact with its adjacent provenance fact."""
    for path in paths:
        pending: dict[str, Any] | None = None
        with path.open(encoding="utf-8") as source:
            for expression in _expressions(source):
                tree = _parse(expression)
                if not (
                    isinstance(tree, list)
                    and len(tree) == 3
                    and tree[0] == ":"
                    and isinstance(tree[2], list)
                    and len(tree[2]) == 3
                    and tree[2][0] == "≞"
                    and isinstance(tree[2][1], list)
                    and isinstance(tree[2][2], list)
                ):
                    continue
                evidence_id = str(tree[1])
                fact = tree[2][1]
                stv = tree[2][2]
                if not fact or not stv or stv[0] != "stv" or len(stv) != 3:
                    continue
                if fact[0] == "evidence_provenance":
                    if pending is not None and str(fact[1]) == pending["evidence_id"]:
                        pending["provenance"] = {
                            "source": str(fact[2]),
                            "source_record_id": str(fact[3]),
                            "source_uri": str(fact[4]),
                            "source_version": str(fact[5]),
                            "license": str(fact[6]),
                            "transformation": str(fact[7]),
                            "origin": str(fact[8]),
                        }
                        yield pending
                        pending = None
                    continue
                if pending is not None:
                    yield pending
                pending = {
                    "contract_version": _CONTRACT_VERSION,
                    "kind": str(fact[0]),
                    "evidence_id": evidence_id,
                    "truth": {"strength": float(stv[1]), "confidence": float(stv[2])},
                    "_fact": fact,
                }
        if pending is not None:
            yield pending


class MettaVPredicateEvidenceProvider(CanonicalJsonlEvidenceProvider):
    """Adapter for canonical typed V-predicate MeTTa documents."""

    def __init__(self, paths: Sequence[str | Path]):
        self.paths = tuple(Path(path).resolve() for path in paths)
        if not self.paths or any(not path.is_file() for path in self.paths):
            raise FileNotFoundError("all typed MeTTa provider paths must exist")
        self._diagnostics: set[str] = set()

    def _records(self) -> Iterator[dict[str, Any]]:
        for record in _metta_records(self.paths):
            fact = record.pop("_fact")
            kind = record["kind"]
            if kind == "has_scoped_property" and len(fact) == 6:
                record.update(
                    edge_id=str(fact[1]),
                    concept=str(fact[2]),
                    perspective=str(fact[3]),
                    property_id=str(fact[4]),
                    property_name=str(fact[5]),
                )
            elif kind == "scoped_property_holds_in" and len(fact) == 5:
                record.update(
                    edge_id=str(fact[1]),
                    property_id=str(fact[2]),
                    perspective=str(fact[3]),
                    world=str(fact[4]),
                )
            elif kind == "has_predicate" and len(fact) == 5:
                record.update(
                    edge_id=str(fact[1]),
                    concept=str(fact[2]),
                    perspective=str(fact[3]),
                    predicate=fact[4],
                )
            yield record


def _default_runner(command: list[str]) -> str:
    completed = subprocess.run(command, check=False, capture_output=True, text=True)
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.strip() or completed.stdout.strip())
    return completed.stdout


class PathMapEvidenceProvider(EvidenceProvider):
    """Read the immutable PathMap query surface without changing PathMap internals."""

    def __init__(
        self,
        index: str | Path,
        *,
        executable: str | Path,
        runner: Callable[[list[str]], str] = _default_runner,
    ) -> None:
        self.index = Path(index).resolve()
        self.executable = Path(executable).resolve()
        if not self.index.is_dir():
            raise FileNotFoundError(self.index)
        if not self.executable.is_file():
            raise FileNotFoundError(self.executable)
        self._runner = runner
        self._property_names: dict[tuple[str, str], tuple[str, ...]] = {}
        self._diagnostics: set[str] = set()

    def _query(self, command: str, perspective: str, *options: str) -> tuple[dict[str, str], ...]:
        args = [
            str(self.executable),
            command,
            "--index",
            str(self.index),
            "--perspective",
            perspective,
            *options,
        ]
        rows: list[dict[str, str]] = []
        for line in self._runner(args).splitlines():
            if not line or line.startswith("  "):
                continue
            row: dict[str, str] = {}
            for field in line.split("\t"):
                key, separator, value = field.partition("=")
                if separator:
                    row[key] = value
            if row:
                rows.append(row)
        return tuple(rows)

    @staticmethod
    def _row_common(row: Mapping[str, str]) -> tuple[EvidenceTruth, tuple[str, ...], EvidenceOrigin]:
        return (
            EvidenceTruth(float(row["strength"]), float(row["confidence"])),
            _provenance(row.get("provenance"), fallback=f"pathmap:{row['evidence']}"),
            _origin(row.get("origin")),
        )

    def properties(self, concept: str, perspective: str) -> Iterable[PropertyEvidence]:
        rows = self._query("properties", perspective, "--concept", concept)
        names: list[str] = []
        for row in rows:
            truth, provenance, origin = self._row_common(row)
            names.append(row["feature"])
            yield PropertyEvidence(
                row["evidence"],
                row["feature"],
                row["concept"],
                row["feature"],
                perspective,
                truth,
                provenance,
                origin,
            )
        self._property_names[(canonical_identifier(concept), canonical_identifier(perspective))] = tuple(names)

    def worlds(
        self,
        concept: str,
        perspective: str,
        property_ids: frozenset[str],
    ) -> Iterable[WorldSupportEvidence]:
        del property_ids
        key = (canonical_identifier(concept), canonical_identifier(perspective))
        for property_name in self._property_names.get(key, ()):
            rows = self._query(
                "worlds",
                perspective,
                "--concept",
                concept,
                "--property",
                property_name,
            )
            for row in rows:
                truth, provenance, origin = self._row_common(row)
                yield WorldSupportEvidence(
                    row["evidence"],
                    property_name,
                    row["world"],
                    (
                        perspective
                        if row.get("evaluation_perspective") in {None, "-"}
                        else row["evaluation_perspective"]
                    ),
                    truth,
                    provenance,
                    origin,
                )

    def relations(self, concept: str, perspective: str) -> Iterable[RelationEvidence]:
        rows = self._query(
            "algebra", perspective, "--concept", concept, "--family", "predicate"
        )
        for row in rows:
            parts = _relation_parts(row.get("feature", ""))
            if parts is None:
                self._diagnostics.add(
                    f"unsupported non-binary PathMap predicate {row.get('evidence', '<unknown>')}"
                )
                continue
            truth, provenance, origin = self._row_common(row)
            yield RelationEvidence(
                row["evidence"],
                parts[0],
                parts[1],
                parts[2],
                perspective,
                truth,
                provenance,
                origin,
                None,
            )

    def diagnostics(self) -> tuple[str, ...]:
        return tuple(sorted(self._diagnostics))
