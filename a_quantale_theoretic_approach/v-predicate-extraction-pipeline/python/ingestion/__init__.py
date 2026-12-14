"""Knowledge Ingestion Framework for Conceptual Blending AtomSpaces."""

from __future__ import annotations

from .acquisition import (
    AcquisitionConfig,
    ProvenanceType,
    SourceAcquisitionEngine,
    SourceAcquisitionError,
    SourceArtifact,
)
from .base_adapter import BaseSourceAdapter
from .chebi_adapter import ChebiAdapter
from .conceptnet_adapter import ConceptNetAdapter
from .go_adapter import GeneOntologyAdapter
from .openmath_adapter import OpenMathAdapter
from .models import (
    FactType,
    IngestionProvenance,
    KnowledgeSource,
    MettaFact,
    NormalizedRecord,
    RawRecord,
)
from .orchestrator import IngestionSummary, MultiSourceOrchestrator
from .quality import (
    QUALITY_REPORT_VERSION,
    StreamingQualityValidator,
    audit_snapshot,
    record_content_sha256,
)
from .readiness import (
    DEFAULT_FIVE_SOURCE_PROBES,
    READINESS_REPORT_VERSION,
    DomainProbe,
    ReadinessEvaluationError,
    evaluate_domain_probes,
    evaluate_readiness,
    load_pinned_sources,
)
from .sinks import BaseSink, InMemoryTestSink, MettaFileSink, PathMapSink
from .wordnet_adapter import WordNetAdapter, safe_metta_symbol

__all__ = [
    "AcquisitionConfig",
    "BaseSink",
    "BaseSourceAdapter",
    "ChebiAdapter",
    "ConceptNetAdapter",
    "DEFAULT_FIVE_SOURCE_PROBES",
    "DomainProbe",
    "FactType",
    "GeneOntologyAdapter",
    "InMemoryTestSink",
    "IngestionProvenance",
    "IngestionSummary",
    "KnowledgeSource",
    "MettaFact",
    "MettaFileSink",
    "MultiSourceOrchestrator",
    "NormalizedRecord",
    "OpenMathAdapter",
    "PathMapSink",
    "ProvenanceType",
    "QUALITY_REPORT_VERSION",
    "READINESS_REPORT_VERSION",
    "RawRecord",
    "ReadinessEvaluationError",
    "SourceAcquisitionEngine",
    "SourceAcquisitionError",
    "SourceArtifact",
    "StreamingQualityValidator",
    "WordNetAdapter",
    "audit_snapshot",
    "evaluate_domain_probes",
    "evaluate_readiness",
    "load_pinned_sources",
    "record_content_sha256",
    "safe_metta_symbol",
]
