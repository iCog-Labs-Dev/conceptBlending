"""Perspective-aware, property-level enriched Hom extraction."""

from .atomspace import ConceptAtomspaceReader, RawRelationEvidence, RelationEvidence
from .builder import (
    HomBuilder,
    PerspectivePolicy,
    normalize_raw_evidence,
    policies,
    saturating_weight,
)
from .contracts import (
    EvidenceOrigin,
    ExtractionStatus,
    HomExtractionRequest,
    HomExtractionResult,
    HomTrace,
    PropertyObject,
    RelationshipEvidence,
    SpaceKind,
)

__all__ = [
    "ConceptAtomspaceReader",
    "EvidenceOrigin",
    "ExtractionStatus",
    "HomBuilder",
    "HomExtractionRequest",
    "HomExtractionResult",
    "HomTrace",
    "PerspectivePolicy",
    "PropertyObject",
    "RawRelationEvidence",
    "RelationEvidence",
    "RelationshipEvidence",
    "SpaceKind",
    "normalize_raw_evidence",
    "policies",
    "saturating_weight",
]
