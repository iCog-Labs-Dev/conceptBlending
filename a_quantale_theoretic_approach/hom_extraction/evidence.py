"""Source-neutral evidence contracts for automatic Hom input preparation."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import math
import re
from typing import Iterable

from .contracts import EvidenceOrigin


_SEPARATORS = re.compile(r"[^a-z0-9]+")


def canonical_identifier(value: str) -> str:
    """Normalize external identifiers to the symbols used by Hom contracts."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("identifier must be a non-empty string")
    normalized = _SEPARATORS.sub("_", value.strip().lower()).strip("_")
    if not normalized:
        raise ValueError(f"identifier has no canonical characters: {value!r}")
    if normalized[0].isdigit():
        normalized = f"n_{normalized}"
    return normalized


def canonical_relation(value: str) -> str:
    """Normalize relation spellings while treating underscores as cosmetic."""
    return canonical_identifier(value).replace("_", "")


@dataclass(frozen=True)
class EvidenceTruth:
    strength: float
    confidence: float

    def __post_init__(self) -> None:
        for field_name, value in (
            ("strength", self.strength),
            ("confidence", self.confidence),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
                or not 0.0 <= float(value) <= 1.0
            ):
                raise ValueError(f"{field_name} must be finite and in [0, 1]")

    @property
    def degree(self) -> float:
        """Conservative scalar used until Objective Two builds full Hom-values."""
        return float(self.strength) * float(self.confidence)


@dataclass(frozen=True)
class PropertyEvidence:
    evidence_id: str
    property_id: str
    concept: str
    property_name: str
    perspective: str
    truth: EvidenceTruth
    provenance: tuple[str, ...]
    origin: EvidenceOrigin

    def __post_init__(self) -> None:
        for name in ("evidence_id", "property_id", "concept", "property_name", "perspective"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not self.provenance:
            raise ValueError("property evidence requires provenance")
        if not isinstance(self.origin, EvidenceOrigin):
            object.__setattr__(self, "origin", EvidenceOrigin(self.origin))


@dataclass(frozen=True)
class WorldSupportEvidence:
    evidence_id: str
    property_id: str
    world: str
    evaluation_perspective: str
    truth: EvidenceTruth
    provenance: tuple[str, ...]
    origin: EvidenceOrigin

    def __post_init__(self) -> None:
        for name in ("evidence_id", "property_id", "world", "evaluation_perspective"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not self.provenance:
            raise ValueError("world-support evidence requires provenance")
        if not isinstance(self.origin, EvidenceOrigin):
            object.__setattr__(self, "origin", EvidenceOrigin(self.origin))


@dataclass(frozen=True)
class RelationEvidence:
    evidence_id: str
    relation: str
    source: str
    target: str
    perspective: str
    truth: EvidenceTruth
    provenance: tuple[str, ...]
    origin: EvidenceOrigin
    evaluation_perspective: str | None = None

    def __post_init__(self) -> None:
        for name in ("evidence_id", "relation", "source", "target", "perspective"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be a non-empty string")
        if not self.provenance:
            raise ValueError("relationship evidence requires provenance")
        if not isinstance(self.origin, EvidenceOrigin):
            object.__setattr__(self, "origin", EvidenceOrigin(self.origin))


class EvidenceProvider(ABC):
    """Storage-neutral, streaming boundary used by the Hom extractor."""

    @abstractmethod
    def properties(self, concept: str, perspective: str) -> Iterable[PropertyEvidence]:
        """Yield property declarations for a concept and requested perspective."""

    @abstractmethod
    def worlds(
        self,
        concept: str,
        perspective: str,
        property_ids: frozenset[str],
    ) -> Iterable[WorldSupportEvidence]:
        """Yield possible-world support for selected property declarations."""

    @abstractmethod
    def relations(self, concept: str, perspective: str) -> Iterable[RelationEvidence]:
        """Yield relationship evidence potentially connecting selected properties."""

    def diagnostics(self) -> tuple[str, ...]:
        """Return deterministic provider-level unsupported/malformed evidence notices."""
        return ()


@dataclass(frozen=True)
class InMemoryEvidenceProvider(EvidenceProvider):
    """Reference provider used by tests and callers with already-normalized facts."""

    property_records: tuple[PropertyEvidence, ...] = ()
    world_records: tuple[WorldSupportEvidence, ...] = ()
    relation_records: tuple[RelationEvidence, ...] = ()

    def properties(self, concept: str, perspective: str) -> Iterable[PropertyEvidence]:
        concept_key = canonical_identifier(concept)
        perspective_key = canonical_identifier(perspective)
        return (
            item
            for item in self.property_records
            if canonical_identifier(item.concept) == concept_key
            and canonical_identifier(item.perspective) == perspective_key
        )

    def worlds(
        self,
        concept: str,
        perspective: str,
        property_ids: frozenset[str],
    ) -> Iterable[WorldSupportEvidence]:
        del concept, perspective
        keys = frozenset(canonical_identifier(item) for item in property_ids)
        return (
            item
            for item in self.world_records
            if canonical_identifier(item.property_id) in keys
        )

    def relations(self, concept: str, perspective: str) -> Iterable[RelationEvidence]:
        del concept
        perspective_key = canonical_identifier(perspective)
        return (
            item
            for item in self.relation_records
            if canonical_identifier(item.perspective) == perspective_key
        )
