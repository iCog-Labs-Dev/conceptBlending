"""Canonical contracts for perspective-aware, property-level Hom extraction.

The parent concepts select the spaces being blended; they are not the objects of
the enriched categories built at this modeling level. Each category object is a
represented property and every ordered property pair receives a value in the
project's canonical ``ProductQuantale``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType

from a_quantale_theoretic_approach.core_representation.product_quantale import (
    ProductQuantale,
)
from a_quantale_theoretic_approach.core_representation.v_enriched import VCategory
from a_quantale_theoretic_approach.core_representation.world_atom import (
    WorldAtom,
    WorldLike,
    coerce_world_atom,
)


class SpaceKind(str, Enum):
    INPUT = "input"
    GENERIC = "generic"
    BLEND = "blend"


class EvidenceOrigin(str, Enum):
    ASSERTED = "asserted"
    INFERRED = "inferred"
    GENERATED = "generated"
    SESSION = "session"
    CORRECTED = "corrected"


class ExtractionStatus(str, Enum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    BLOCKED = "blocked"


def _required_text(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string.")
    return value.strip()


@dataclass(frozen=True)
class PropertyObject:
    """One property object in an input, generic, or blend enriched category."""

    space_name: str
    concept_name: str
    property_name: str
    perspective: str
    support: ProductQuantale = field(compare=False, hash=False, repr=False)
    provenance: tuple[str, ...] = field(default=(), compare=False, hash=False)
    world_contexts: tuple[tuple[str, str], ...] = field(
        default=(), compare=False, hash=False
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "space_name", _required_text(self.space_name, "space_name"))
        object.__setattr__(
            self, "concept_name", _required_text(self.concept_name, "concept_name")
        )
        object.__setattr__(
            self, "property_name", _required_text(self.property_name, "property_name")
        )
        object.__setattr__(
            self, "perspective", _required_text(self.perspective, "perspective")
        )
        if not isinstance(self.support, ProductQuantale):
            raise TypeError("PropertyObject.support must be a ProductQuantale.")
        object.__setattr__(
            self,
            "provenance",
            tuple(_required_text(item, "provenance item") for item in self.provenance),
        )
        object.__setattr__(
            self,
            "world_contexts",
            tuple(
                sorted(
                    {
                        (
                            _required_text(perspective, "world context perspective"),
                            _required_text(world, "world context world"),
                        )
                        for perspective, world in self.world_contexts
                    }
                )
            ),
        )

    @property
    def key(self) -> tuple[str, str, str, str]:
        return (self.space_name, self.concept_name, self.perspective, self.property_name)

    @property
    def label(self) -> str:
        return self.property_name


@dataclass(frozen=True)
class RelationshipEvidence:
    """Normalized evidence for one directed relationship between two properties."""

    evidence_id: str
    relation: str
    source: PropertyObject
    target: PropertyObject
    perspective: str
    value: ProductQuantale
    provenance: tuple[str, ...]
    origin: EvidenceOrigin
    evaluation_perspective: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "evidence_id", _required_text(self.evidence_id, "evidence_id")
        )
        object.__setattr__(self, "relation", _required_text(self.relation, "relation"))
        object.__setattr__(
            self, "perspective", _required_text(self.perspective, "perspective")
        )
        if not isinstance(self.source, PropertyObject) or not isinstance(
            self.target, PropertyObject
        ):
            raise TypeError("RelationshipEvidence endpoints must be PropertyObject values.")
        if self.source.space_name != self.target.space_name:
            raise ValueError("RelationshipEvidence endpoints must belong to one space.")
        if not isinstance(self.value, ProductQuantale):
            raise TypeError("RelationshipEvidence.value must be a ProductQuantale.")
        universes = {
            self.source.support.universal_set,
            self.target.support.universal_set,
            self.value.universal_set,
        }
        if len(universes) != 1:
            raise ValueError("Relationship evidence and endpoints must share one universe.")
        object.__setattr__(
            self,
            "provenance",
            tuple(_required_text(item, "provenance item") for item in self.provenance),
        )
        if not self.provenance:
            raise ValueError("RelationshipEvidence requires at least one provenance item.")
        if not isinstance(self.origin, EvidenceOrigin):
            object.__setattr__(self, "origin", EvidenceOrigin(self.origin))
        if self.evaluation_perspective is not None:
            object.__setattr__(
                self,
                "evaluation_perspective",
                _required_text(self.evaluation_perspective, "evaluation_perspective"),
            )

    @property
    def worlds(self) -> frozenset[WorldAtom]:
        return self.value.logic.value

    @property
    def strength(self) -> float:
        return self.value.tv.value


@dataclass(frozen=True)
class HomTrace:
    """One bounded evidence path supporting a direct or composed Hom-value."""

    nodes: tuple[PropertyObject, ...]
    relations: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    value: ProductQuantale

    def __post_init__(self) -> None:
        if not self.nodes:
            raise ValueError("HomTrace requires at least one property node.")
        if any(not isinstance(node, PropertyObject) for node in self.nodes):
            raise TypeError("HomTrace nodes must be PropertyObject values.")
        is_identity = len(self.nodes) == 1 and self.relations == ("identity",)
        if not is_identity and len(self.relations) != len(self.nodes) - 1:
            raise ValueError("HomTrace relations must connect each adjacent node pair.")
        if is_identity and self.evidence_ids:
            raise ValueError("Identity traces must not claim external evidence.")
        if not is_identity and len(self.evidence_ids) != len(self.relations):
            raise ValueError("Each non-identity trace relation requires one evidence ID.")
        if not isinstance(self.value, ProductQuantale):
            raise TypeError("HomTrace.value must be a ProductQuantale.")


@dataclass(frozen=True)
class HomExtractionRequest:
    """All source-independent inputs needed to build one enriched category."""

    space_name: str
    concept_name: str
    space_kind: SpaceKind
    perspective: str
    universe: tuple[WorldLike, ...]
    properties: tuple[PropertyObject, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "space_name", _required_text(self.space_name, "space_name"))
        object.__setattr__(
            self, "concept_name", _required_text(self.concept_name, "concept_name")
        )
        object.__setattr__(
            self, "perspective", _required_text(self.perspective, "perspective")
        )
        if not isinstance(self.space_kind, SpaceKind):
            object.__setattr__(self, "space_kind", SpaceKind(self.space_kind))
        universe = tuple(dict.fromkeys(coerce_world_atom(item) for item in self.universe))
        if not universe:
            raise ValueError("HomExtractionRequest requires a non-empty world universe.")
        object.__setattr__(self, "universe", universe)
        properties = tuple(self.properties)
        if not properties:
            raise ValueError("HomExtractionRequest requires at least one property object.")
        if any(not isinstance(item, PropertyObject) for item in properties):
            raise TypeError("HomExtractionRequest.properties must contain PropertyObject values.")
        names = [item.property_name for item in properties]
        if len(names) != len(set(names)):
            raise ValueError("Property names must be unique within an extraction request.")
        expected_universe = frozenset(universe)
        for item in properties:
            if (
                item.space_name != self.space_name
                or item.concept_name != self.concept_name
                or item.perspective != self.perspective
            ):
                raise ValueError("Property metadata must match its extraction request.")
            if item.support.universal_set != expected_universe:
                raise ValueError("Every property support value must use the request universe.")
        object.__setattr__(self, "properties", properties)

    @property
    def property_set(self) -> frozenset[PropertyObject]:
        return frozenset(self.properties)


@dataclass(frozen=True)
class HomExtractionResult:
    """Validated outcome of one category-level Hom extraction request."""

    request: HomExtractionRequest
    status: ExtractionStatus
    category: VCategory | None
    traces: Mapping[tuple[PropertyObject, PropertyObject], tuple[HomTrace, ...]] = field(
        default_factory=dict
    )
    diagnostics: tuple[str, ...] = ()
    source_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.request, HomExtractionRequest):
            raise TypeError("HomExtractionResult.request must be a HomExtractionRequest.")
        if not isinstance(self.status, ExtractionStatus):
            object.__setattr__(self, "status", ExtractionStatus(self.status))
        if self.status is ExtractionStatus.COMPLETE and self.category is None:
            raise ValueError("A complete extraction result requires a category.")
        if self.category is not None:
            if not isinstance(self.category, VCategory):
                raise TypeError("HomExtractionResult.category must be a VCategory or None.")
            if self.category.object_set != self.request.property_set:
                raise ValueError("Result category objects must exactly match request properties.")
            if self.category.universe != frozenset(self.request.universe):
                raise ValueError("Result category and request must share one universe.")
        copied_traces: dict[
            tuple[PropertyObject, PropertyObject], tuple[HomTrace, ...]
        ] = {}
        for key, values in self.traces.items():
            if not isinstance(key, tuple) or len(key) != 2:
                raise TypeError("Trace keys must be ordered property pairs.")
            if key[0] not in self.request.property_set or key[1] not in self.request.property_set:
                raise ValueError("Trace endpoints must belong to the request.")
            copied_traces[key] = tuple(values)
        object.__setattr__(self, "traces", MappingProxyType(copied_traces))
        object.__setattr__(
            self,
            "diagnostics",
            tuple(_required_text(item, "diagnostic") for item in self.diagnostics),
        )
