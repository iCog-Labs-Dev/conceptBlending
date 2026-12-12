"""Staged text boundary for the Hom enrichment stage, run before the PeTTa query.

Callers pass frozen MeTTa text and receive one MeTTa expression back: either the ``HomEnrichmentResult`` report or the
complete ``OptimalityEnrichmentArtifacts`` atom, which is then supplied to ``q-run-complete-blend-pipeline`` as its
artifacts argument.  PeTTa never calls into this module.  Evidence-level problems come back as diagnostics; an
unexpected Python exception is logged with its traceback and returned as a ``Blocked`` report or ``()``.

Logging: set ``HOM_LOG_LEVEL`` (default ``INFO``).  INFO prints one ``[HOM][STAGE]`` line per stage; ``DEBUG`` adds
per-item diagnostics.
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
if str(REPOSITORY_ROOT) not in sys.path:
    sys.path.insert(0, str(REPOSITORY_ROOT))

from a_quantale_theoretic_approach.hom_extraction.diagnostics import (  # noqa: E402
    LOGGER, HomDiagnostic, Severity,
)
from a_quantale_theoretic_approach.hom_extraction.enrichment import (  # noqa: E402
    HomEnrichmentResult, build_hom_enrichment, parse_comparisons, parse_evidence_source, parse_external_evidence,
)


def configure_logging() -> bool:
    """Attach one stderr handler to the Hom logger; idempotent."""
    if not LOGGER.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(logging.Formatter("%(message)s"))
        LOGGER.addHandler(handler)
        LOGGER.propagate = False
    LOGGER.setLevel(getattr(logging, os.environ.get("HOM_LOG_LEVEL", "INFO").upper(), logging.INFO))
    return True


def _blocked_text(message: str) -> str:
    diagnostic = HomDiagnostic("bridge-exception", Severity.ERROR, "hom_enrichment_support", message)
    return (
        "(HomEnrichmentResult Blocked (Categories ()) (Artifacts ()) (SemanticCoherence ()) "
        f"(Recoverability () ()) (Verification none) (Diagnostics ({diagnostic.to_metta()})))"
    )


def _enrich(perspective, source_a, source_b, blend, property_mappings, world_clusters,
            evidence_source, comparisons, generic_name) -> HomEnrichmentResult:
    cocones, scope = parse_comparisons(str(comparisons))
    return build_hom_enrichment(
        perspective=str(perspective),
        source_a=str(source_a),
        source_b=str(source_b),
        blend=str(blend),
        property_mappings=str(property_mappings),
        world_clusters=str(world_clusters),
        provider=parse_evidence_source(str(evidence_source)),
        generic_name=str(generic_name).strip() or None,
        comparisons=cocones,
        scope=scope,
    )


def build_hom_enrichment_text(
    perspective: object,
    source_a: object,
    source_b: object,
    blend: object,
    property_mappings: object,
    world_clusters: object,
    evidence_source: object,
    comparisons: object,
    generic_name: object = "",
) -> str:
    """Run the Hom enrichment stage on frozen MeTTa text and return ``HomEnrichmentResult`` text."""
    try:
        return _enrich(perspective, source_a, source_b, blend, property_mappings, world_clusters,
                       evidence_source, comparisons, generic_name).to_metta()
    except Exception as error:  # noqa: BLE001 - boundary to a text consumer that cannot show tracebacks
        LOGGER.exception("[HOM][STAGE] bridge status=exception")
        return _blocked_text(f"{type(error).__name__}: {error}")


def build_optimality_artifacts_text(
    perspective: object,
    source_a: object,
    source_b: object,
    blend: object,
    property_mappings: object,
    world_clusters: object,
    evidence_source: object,
    comparisons: object,
    generic_name: object,
    external_evidence: object,
) -> str:
    """Return the ``OptimalityEnrichmentArtifacts`` atom for the pipeline's artifacts argument, or ``()``."""
    try:
        result = _enrich(perspective, source_a, source_b, blend, property_mappings, world_clusters,
                         evidence_source, comparisons, generic_name)
        return result.optimality_artifacts_metta(parse_external_evidence(str(external_evidence)))
    except Exception:  # noqa: BLE001 - boundary to a text consumer that cannot show tracebacks
        LOGGER.exception("[HOM][STAGE] bridge status=exception")
        return "()"
